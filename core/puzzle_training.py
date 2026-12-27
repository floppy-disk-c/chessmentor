import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import hashlib
import json
from pathlib import Path
import random
import time

import chess
import zstandard

from database.db import get_connection
from core.lichess_api import get_next_puzzle
_PUZZLE_FIELDS = {
    "PuzzleId",
    "FEN",
    "Moves",
    "Rating",
    "RatingDeviation",
    "Popularity",
    "NbPlays",
    "Themes",
    "GameUrl",
}


def _validate_position_and_moves(fen, move_text):
    if not isinstance(fen, str) or not isinstance(move_text, str):
        raise ValueError("Puzzle FEN and move sequence must be text")
    board = chess.Board(fen)
    if not board.is_valid():
        raise ValueError("Invalid FEN position")
    moves = move_text.split()
    if len(moves) < 2:
        raise ValueError("Puzzle must have a setup move and solution")
    for uci in moves:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError as error:
            raise ValueError(f"Invalid UCI move: {uci}") from error
        if move not in board.legal_moves:
            raise ValueError(f"Illegal UCI move: {uci}")
        board.push(move)
    return moves


def _puzzle_field(puzzle, database_name, lichess_name):
    if database_name in puzzle:
        return puzzle[database_name]
    if lichess_name in puzzle:
        return puzzle[lichess_name]
    raise KeyError(f"Puzzle is missing required field {lichess_name!r}")


def _source_key(path):
    source = Path(path).resolve()
    stat = source.stat()
    return f"{source}:{stat.st_size}:{stat.st_mtime_ns}"


def import_puzzle_file(path, *, batch_size=500, max_rows=None, on_progress=None):
    """Stream a Lichess .csv.zst file into SQLite, resuming committed rows."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    source_path = Path(path).resolve()
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    source_key = _source_key(source_path)

    with get_connection() as connection:
        previous = connection.execute(
            "SELECT * FROM puzzle_imports WHERE source_key = ?",
            (source_key,),
        ).fetchone()
        if previous and previous["status"] == "completed":
            return dict(previous)
        processed = previous["processed_rows"] if previous else 0
        imported_total = previous["imported_count"] if previous else 0
        errors_total = previous["error_count"] if previous else 0
        connection.execute("""
            INSERT INTO puzzle_imports (
                source_key, source_path, processed_rows, imported_count,
                error_count, status
            )
            VALUES (?, ?, ?, ?, ?, 'in_progress')
            ON CONFLICT(source_key) DO UPDATE SET
                status = 'in_progress',
                last_error = NULL,
                updated_at = CURRENT_TIMESTAMP
        """, (
            source_key,
            str(source_path),
            processed,
            imported_total,
            errors_total,
        ))

    try:
        with source_path.open("rb") as compressed:
            reader = zstandard.ZstdDecompressor().stream_reader(compressed)
            text = io.TextIOWrapper(reader, encoding="utf-8", newline="")
            rows = csv.DictReader(text)
            if not rows.fieldnames or not _PUZZLE_FIELDS.issubset(rows.fieldnames):
                raise ValueError("The file is missing required Lichess puzzle columns")

            row_number = 0
            run_rows = 0
            stopped_early = False
            batch = []
            batch_errors = []
            for record in rows:
                row_number += 1
                if row_number <= processed:
                    continue
                if max_rows is not None and run_rows >= max_rows:
                    row_number -= 1
                    stopped_early = True
                    break
                run_rows += 1
                puzzle_id = (record.get("PuzzleId") or "").strip()
                try:
                    if not puzzle_id:
                        raise ValueError("PuzzleId is empty")
                    for field_name in (
                        "FEN",
                        "Moves",
                        "Rating",
                        "RatingDeviation",
                        "Popularity",
                        "NbPlays",
                        "Themes",
                        "GameUrl",
                    ):
                        if record.get(field_name) is None:
                            raise ValueError(f"{field_name} is missing")
                    for field_name in (
                        "Rating",
                        "RatingDeviation",
                        "Popularity",
                        "NbPlays",
                    ):
                        int(record[field_name])
                    moves = _validate_position_and_moves(
                        record["FEN"].strip(),
                        record["Moves"].strip(),
                    )
                    batch.append((puzzle_id, record, moves))
                except (
                    KeyError,
                    TypeError,
                    ValueError,
                ) as error:
                    batch_errors.append(
                        (source_key, row_number, puzzle_id or None, str(error))
                    )
                if len(batch) + len(batch_errors) >= batch_size:
                    imported_total, errors_total = _commit_puzzle_batch(
                        source_key,
                        str(source_path),
                        row_number,
                        batch,
                        batch_errors,
                        imported_total,
                        errors_total,
                    )
                    batch.clear()
                    batch_errors.clear()
                    if on_progress:
                        on_progress(row_number, imported_total, errors_total)

            if batch or batch_errors:
                imported_total, errors_total = _commit_puzzle_batch(
                    source_key,
                    str(source_path),
                    row_number,
                    batch,
                    batch_errors,
                    imported_total,
                    errors_total,
                )
            completed = not stopped_early
            status = "completed" if completed else "in_progress"
            with get_connection() as connection:
                connection.execute("""
                    UPDATE puzzle_imports
                    SET processed_rows = ?, imported_count = ?, error_count = ?,
                        status = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE source_key = ?
                """, (
                    row_number,
                    imported_total,
                    errors_total,
                    status,
                    source_key,
                ))
            result = {
                "source_key": source_key,
                "source_path": str(source_path),
                "processed_rows": row_number,
                "imported_count": imported_total,
                "error_count": errors_total,
                "status": status,
            }
            return result
    except Exception as error:
        with get_connection() as connection:
            connection.execute("""
                UPDATE puzzle_imports
                SET status = 'failed', last_error = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE source_key = ?
            """, (str(error), source_key))
        raise


def _commit_puzzle_batch(
    source_key,
    source_path,
    row_number,
    puzzles,
    errors,
    imported_total,
    errors_total,
):
    with get_connection() as connection:
        for puzzle_id, record, moves in puzzles:
            values = (
                record["FEN"].strip(),
                " ".join(moves),
                int(record["Rating"]),
                int(record["RatingDeviation"]),
                int(record["Popularity"]),
                int(record["NbPlays"]),
                record["Themes"].strip(),
                record["GameUrl"].strip(),
            )
            cursor = connection.execute("""
                INSERT OR IGNORE INTO puzzles (
                    puzzle_id, fen, moves, rating, rating_deviation, popularity,
                    nb_plays, themes, game_url, validation_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'valid')
            """, (puzzle_id, *values))
            if cursor.rowcount:
                imported_total += 1
                connection.executemany(
                    "INSERT OR IGNORE INTO puzzle_themes (puzzle_id, theme) VALUES (?, ?)",
                    [(puzzle_id, theme) for theme in record["Themes"].split()],
                )
            else:
                existing = connection.execute("""
                    SELECT fen, moves, rating, rating_deviation, popularity,
                        nb_plays, themes, game_url
                    FROM puzzles WHERE puzzle_id = ?
                """, (puzzle_id,)).fetchone()
                old_values = tuple(existing)
                if old_values != values:
                    connection.execute("""
                        UPDATE puzzles SET
                            fen = ?, moves = ?, rating = ?, rating_deviation = ?,
                            popularity = ?, nb_plays = ?, themes = ?, game_url = ?,
                            imported_at = CURRENT_TIMESTAMP,
                            validation_status = 'valid', available = 1
                        WHERE puzzle_id = ?
                    """, (*values, puzzle_id))
                    connection.execute(
                        "DELETE FROM puzzle_themes WHERE puzzle_id = ?",
                        (puzzle_id,),
                    )
                    connection.executemany(
                        "INSERT OR IGNORE INTO puzzle_themes (puzzle_id, theme) VALUES (?, ?)",
                        [
                            (puzzle_id, theme)
                            for theme in record["Themes"].split()
                        ],
                    )
        connection.executemany("""
            INSERT OR IGNORE INTO puzzle_import_errors (
                source_key, row_number, puzzle_id, error
            )
            VALUES (?, ?, ?, ?)
        """, errors)
        errors_total += len(errors)
        connection.execute("""
            UPDATE puzzle_imports
            SET source_path = ?, processed_rows = ?, imported_count = ?,
                error_count = ?, updated_at = CURRENT_TIMESTAMP
            WHERE source_key = ?
        """, (
            source_path,
            row_number,
            imported_total,
            errors_total,
            source_key,
        ))
    return imported_total, errors_total


def list_puzzle_themes():
    with get_connection() as connection:
        return [
            row["theme"]
            for row in connection.execute(
                "SELECT DISTINCT theme FROM puzzle_themes ORDER BY theme COLLATE NOCASE"
            )
        ]


def get_puzzle_count(theme=None, *, one_move_only=False):
    conditions = ["p.available = 1", "p.validation_status = 'valid'"]
    parameters = []
    if theme:
        conditions.append("""
            EXISTS (
                SELECT 1 FROM puzzle_themes t
                WHERE t.puzzle_id = p.puzzle_id AND t.theme = ? COLLATE NOCASE
            )
        """)
        parameters.append(theme)
    table = "one_move_puzzles" if one_move_only else "puzzles"
    with get_connection() as connection:
        return connection.execute(
            f"SELECT COUNT(*) FROM {table} p WHERE {' AND '.join(conditions)}",
            parameters,
        ).fetchone()[0]


def choose_puzzle(target_rating, *, theme=None, one_move_only=False, exclude_id=None):
    conditions = ["p.available = 1", "p.validation_status = 'valid'"]
    parameters = []
    if theme:
        conditions.append("""
            EXISTS (
                SELECT 1 FROM puzzle_themes t
                WHERE t.puzzle_id = p.puzzle_id AND t.theme = ? COLLATE NOCASE
            )
        """)
        parameters.append(theme)
    if exclude_id:
        conditions.append("p.puzzle_id != ?")
        parameters.append(exclude_id)
    parameters.append(target_rating)
    table = "one_move_puzzles" if one_move_only else "puzzles"
    with get_connection() as connection:
        candidates = connection.execute(f"""
            SELECT p.* FROM {table} p
            WHERE {' AND '.join(conditions)}
            ORDER BY ABS(p.rating - ?), p.popularity DESC, p.puzzle_id
            LIMIT 30
        """, parameters).fetchall()
    if not candidates and exclude_id:
        return choose_puzzle(
            target_rating,
            theme=theme,
            one_move_only=one_move_only,
        )
    return dict(random.choice(candidates)) if candidates else None


class PuzzleSelectionError(RuntimeError):
    pass


def difficulty_for_offset(target_offset):
    offset = int(target_offset)
    if offset <= -300:
        return "easiest"
    if offset <= -100:
        return "easier"
    if offset <= 100:
        return "normal"
    if offset <= 300:
        return "harder"
    return "hardest"


def puzzle_was_displayed(username, puzzle_id):
    with get_connection() as connection:
        row = connection.execute(
            "SELECT 1 FROM puzzle_history WHERE username = ? COLLATE NOCASE "
            "AND puzzle_id = ?",
            (_scope(username), puzzle_id),
        ).fetchone()
    return row is not None


def record_puzzle_for_display(username, session_id, puzzle):
    scope = _scope(username)
    solution = puzzle.get("solution")
    if not solution:
        solution = str(puzzle.get("moves", "")).split()
    if not isinstance(solution, (list, tuple)) or not solution:
        raise ValueError("Puzzle solution must contain at least one move")
    fen = puzzle["fen"]
    rating = int(puzzle["rating"])
    puzzle_id = str(puzzle["puzzle_id"])
    themes_value = puzzle.get("themes", "")
    themes = (
        " ".join(themes_value)
        if isinstance(themes_value, (list, tuple))
        else str(themes_value or "")
    )
    moves = " ".join(solution)
    retrieved_at = now_utc()
    with get_connection() as connection:
        connection.execute("""
            INSERT OR IGNORE INTO puzzles (
                puzzle_id, fen, moves, rating, rating_deviation, popularity,
                nb_plays, themes, game_url, validation_status, available
            )
            VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?, 'valid', 1)
        """, (
            puzzle_id,
            fen,
            moves,
            rating,
            themes,
            puzzle.get("game_url"),
        ))
        connection.executemany(
            "INSERT OR IGNORE INTO puzzle_themes (puzzle_id, theme) VALUES (?, ?)",
            [(puzzle_id, theme) for theme in themes.split()],
        )
        connection.execute(
            "INSERT OR IGNORE INTO puzzle_sessions (username, session_id) "
            "VALUES (?, ?)",
            (scope, session_id),
        )
        cursor = connection.execute("""
            INSERT OR IGNORE INTO puzzle_history (
                username, puzzle_id, source, rating, themes, fen, solution,
                solution_only, game_url, session_id, retrieved_at,
                displayed_at, last_displayed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            scope,
            puzzle_id,
            puzzle.get("source", "lichess_api"),
            rating,
            themes,
            fen,
            json.dumps(list(solution)),
            int(bool(puzzle.get("solution_only", True))),
            puzzle.get("game_url"),
            session_id,
            retrieved_at,
            retrieved_at,
            retrieved_at,
        ))
    return bool(cursor.rowcount)


def select_lichess_puzzle(
    username,
    session_id,
    token,
    current_rating,
    *,
    target_offset=0,
    accepted_deviation=100,
    theme=None,
    max_attempts=5,
):
    if current_rating is None:
        raise ValueError("A connected Lichess puzzle rating is required")
    if not 1 <= int(max_attempts) <= 10:
        raise ValueError("Puzzle retries must be between 1 and 10")
    if not 0 <= int(accepted_deviation) <= 1000:
        raise ValueError("Accepted rating deviation must be between 0 and 1000")
    target_rating = max(0, int(current_rating) + int(target_offset))
    difficulty = difficulty_for_offset(target_offset)
    for _ in range(int(max_attempts)):
        puzzle = get_next_puzzle(token, difficulty=difficulty, theme=theme)
        if abs(int(puzzle["rating"]) - target_rating) > int(accepted_deviation):
            continue
        if record_puzzle_for_display(username, session_id, puzzle):
            return puzzle
    raise PuzzleSelectionError(
        f"No new puzzle within {target_rating - int(accepted_deviation)}-"
        f"{target_rating + int(accepted_deviation)} after {max_attempts} "
        "Lichess requests. Adjust the target or accepted deviation and try again."
    )


def get_puzzle_history_entry(username, puzzle_id):
    with get_connection() as connection:
        row = connection.execute("""
            SELECT * FROM puzzle_history
            WHERE username = ? COLLATE NOCASE AND puzzle_id = ?
        """, (_scope(username), puzzle_id)).fetchone()
    if row is None:
        return None
    puzzle = dict(row)
    puzzle["solution"] = json.loads(puzzle["solution"])
    puzzle["moves"] = " ".join(puzzle["solution"])
    puzzle["solution_only"] = bool(puzzle["solution_only"])
    puzzle["marked"] = bool(puzzle["marked"])
    return puzzle


def record_puzzle_revisit(username, puzzle_id):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE puzzle_history SET last_displayed_at = CURRENT_TIMESTAMP
            WHERE username = ? COLLATE NOCASE AND puzzle_id = ? AND marked = 1
        """, (_scope(username), puzzle_id))
    return bool(cursor.rowcount)


def get_puzzle_history(username, limit=50):
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT puzzle_id, source, rating, themes, displayed_at,
                attempt_result, attempted_at, marked
            FROM puzzle_history
            WHERE username = ? COLLATE NOCASE
            ORDER BY displayed_at DESC LIMIT ?
        """, (_scope(username), max(1, min(int(limit), 500)))).fetchall()
    return [dict(row) for row in rows]


def get_marked_puzzles(username):
    with get_connection() as connection:
        puzzle_ids = connection.execute("""
            SELECT puzzle_id FROM puzzle_history
            WHERE username = ? COLLATE NOCASE AND marked = 1
            ORDER BY marked_at DESC
        """, (_scope(username),)).fetchall()
    return [
        get_puzzle_history_entry(username, row["puzzle_id"])
        for row in puzzle_ids
    ]


def set_puzzle_marked(username, puzzle_id, marked):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE puzzle_history SET marked = ?,
                marked_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END
            WHERE username = ? COLLATE NOCASE AND puzzle_id = ?
        """, (int(bool(marked)), int(bool(marked)), _scope(username), puzzle_id))
    return bool(cursor.rowcount)


def finalize_puzzle_attempt(
    username, puzzle_id, solved, *, replace_existing=False
):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE puzzle_history SET attempt_result = ?,
                attempted_at = CURRENT_TIMESTAMP,
                submission_status = 'local_only', submission_error = NULL
            WHERE username = ? COLLATE NOCASE AND puzzle_id = ?
                AND (attempt_result IS NULL OR ? = 1)
        """, (
            int(bool(solved)),
            _scope(username),
            puzzle_id,
            int(bool(replace_existing)),
        ))
    return bool(cursor.rowcount)


def set_lichess_submission_result(
    username,
    puzzle_id,
    *,
    status,
    error=None,
    rating_diff=None,
    rating_after=None,
):
    if status not in {"pending", "submitted", "failed", "local_only"}:
        raise ValueError("Unsupported Lichess submission status")
    with get_connection() as connection:
        connection.execute("""
            UPDATE puzzle_history SET submission_status = ?,
                submission_error = ?, rating_diff = ?, rating_after = ?
            WHERE username = ? COLLATE NOCASE AND puzzle_id = ?
        """, (
            status,
            error,
            rating_diff,
            rating_after,
            _scope(username),
            puzzle_id,
        ))


def save_lichess_connection(username, account, *, token=None):
    fingerprint = (
        hashlib.sha256(token.encode("utf-8")).hexdigest()
        if token
        else None
    )
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO lichess_connections (
                username, lichess_username, puzzle_rating, rating_deviation,
                token_fingerprint
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                rating_updates_enabled = CASE
                    WHEN lichess_connections.lichess_username
                        = excluded.lichess_username
                    THEN lichess_connections.rating_updates_enabled
                    ELSE 0
                END,
                lichess_username = excluded.lichess_username,
                puzzle_rating = excluded.puzzle_rating,
                rating_deviation = excluded.rating_deviation,
                token_fingerprint = excluded.token_fingerprint,
                updated_at = CURRENT_TIMESTAMP
        """, (
            _scope(username),
            account["username"],
            int(account["puzzle_rating"]),
            account.get("rating_deviation"),
            fingerprint,
        ))


def get_lichess_connection(username):
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM lichess_connections WHERE username = ? COLLATE NOCASE",
            (_scope(username),),
        ).fetchone()
    return dict(row) if row else None


def set_lichess_rating_updates(username, enabled):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE lichess_connections SET rating_updates_enabled = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE username = ? COLLATE NOCASE
        """, (int(bool(enabled)), _scope(username)))
    if not cursor.rowcount:
        raise ValueError("Connect a Lichess account before changing this setting")


def get_puzzle_rating_preferences(username):
    with get_connection() as connection:
        row = connection.execute(
            "SELECT target_offset, accepted_deviation "
            "FROM puzzle_rating_preferences WHERE username = ? COLLATE NOCASE",
            (_scope(username),),
        ).fetchone()
    return (
        dict(row)
        if row
        else {"target_offset": 0, "accepted_deviation": 100}
    )


def save_puzzle_rating_preferences(
    username, *, target_offset, accepted_deviation
):
    if not -1000 <= int(target_offset) <= 1000:
        raise ValueError("Target offset must be between -1000 and 1000")
    if not 25 <= int(accepted_deviation) <= 500:
        raise ValueError("Accepted deviation must be between 25 and 500")
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO puzzle_rating_preferences (
                username, target_offset, accepted_deviation
            )
            VALUES (?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                target_offset = excluded.target_offset,
                accepted_deviation = excluded.accepted_deviation,
                updated_at = CURRENT_TIMESTAMP
        """, (_scope(username), int(target_offset), int(accepted_deviation)))


@dataclass
class PuzzleAttempt:
    puzzle_id: str
    board: chess.Board
    moves: tuple[str, ...]
    cursor: int = 1
    completed: bool = False
    solution_only: bool = False

    @classmethod
    def start(cls, puzzle):
        puzzle_id = _puzzle_field(puzzle, "puzzle_id", "PuzzleId")
        if not isinstance(puzzle_id, str) or not puzzle_id:
            raise ValueError("PuzzleId must be non-empty text")
        fen = _puzzle_field(puzzle, "fen", "FEN")
        board = chess.Board(fen)
        solution_only = bool(puzzle.get("solution_only", False))
        if solution_only:
            solution = puzzle.get("solution") or str(
                puzzle.get("moves", "")
            ).split()
            if not solution:
                raise ValueError("Puzzle solution must contain at least one move")
            moves = tuple(solution)
            if not board.is_valid():
                raise ValueError("Invalid FEN position")
            for uci in moves:
                move = chess.Move.from_uci(uci)
                if move not in board.legal_moves:
                    raise ValueError(f"Illegal UCI move: {uci}")
                board.push(move)
            board = chess.Board(fen)
            return cls(puzzle_id, board, moves, 0, False, True)
        move_text = _puzzle_field(puzzle, "moves", "Moves")
        moves = tuple(_validate_position_and_moves(fen, move_text))
        board.push_uci(moves[0])
        return cls(puzzle_id, board, moves)

    def submit(self, uci):
        if self.completed:
            raise ValueError("This puzzle is already complete")
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            return {"correct": False, "complete": False, "fen": self.board.fen()}
        if move not in self.board.legal_moves or uci != self.moves[self.cursor]:
            return {"correct": False, "complete": False, "fen": self.board.fen()}
        self.board.push(move)
        self.cursor += 1
        user_move_parity = 0 if self.solution_only else 1
        while (
            self.cursor < len(self.moves)
            and self.cursor % 2 != user_move_parity
        ):
            self.board.push_uci(self.moves[self.cursor])
            self.cursor += 1
        self.completed = self.cursor >= len(self.moves)
        return {
            "correct": True,
            "complete": self.completed,
            "fen": self.board.fen(),
        }

    def solution_uci(self):
        return self.moves if self.solution_only else self.moves[1:]


def record_puzzle_attempt(username, session_id, puzzle_id, correct, response_ms):
    scope = _scope(username)
    if response_ms < 0:
        raise ValueError("Response time cannot be negative")
    with get_connection() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO puzzle_sessions (username, session_id) VALUES (?, ?)",
            (scope, session_id),
        )
        connection.execute("""
            INSERT INTO puzzle_attempts (
                username, session_id, puzzle_id, correct, response_ms
            )
            VALUES (?, ?, ?, ?, ?)
        """, (scope, session_id, puzzle_id, int(correct), response_ms))
    _update_difficulty(scope)


def _scope(username):
    return str(username or "__local__").strip() or "__local__"


def _update_difficulty(username):
    with get_connection() as connection:
        attempts = connection.execute("""
            SELECT correct, response_ms FROM puzzle_attempts
            WHERE username = ? COLLATE NOCASE
            ORDER BY id DESC LIMIT 10
        """, (username,)).fetchall()
        old = connection.execute(
            "SELECT rating_estimate FROM puzzle_difficulty WHERE username = ? COLLATE NOCASE",
            (username,),
        ).fetchone()
        estimate = old["rating_estimate"] if old else None
        if attempts and estimate is not None:
            accuracy = sum(row["correct"] for row in attempts) / len(attempts)
            avg_response_ms = sum(
                row["response_ms"] for row in attempts
            ) / len(attempts)
            streak = 0
            for row in attempts:
                if not row["correct"]:
                    break
                streak += 1
            if accuracy < 0.5:
                delta = -15
                reason = "recent_accuracy_below_50_percent"
            elif accuracy >= 0.8 and streak >= 3 and avg_response_ms <= 8000:
                delta = 15
                reason = "sustained_accurate_fast_recall"
            elif accuracy >= 0.8 and avg_response_ms <= 5000:
                delta = 5
                reason = "accurate_fast_recall"
            else:
                delta = 0
                reason = ""
            if delta:
                updated_estimate = max(100, min(3000, estimate + delta))
                if updated_estimate != estimate:
                    connection.execute("""
                        UPDATE puzzle_difficulty SET rating_estimate = ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE username = ? COLLATE NOCASE
                    """, (updated_estimate, username))
                    connection.execute("""
                        INSERT INTO puzzle_difficulty_history (
                            username, old_rating, new_rating, reason
                        )
                        VALUES (?, ?, ?, ?)
                    """, (username, estimate, updated_estimate, reason))


def get_puzzle_target_rating(username, rapid_rating):
    if rapid_rating is None:
        raise ValueError("A current Chess.com Rapid rating is required")
    scope = _scope(username)
    rapid_rating = max(100, min(3000, int(rapid_rating)))
    base = max(100, min(3000, rapid_rating + 200))
    with get_connection() as connection:
        row = connection.execute(
            "SELECT rapid_rating, rating_estimate FROM puzzle_difficulty WHERE username = ? COLLATE NOCASE",
            (scope,),
        ).fetchone()
        if row is None:
            connection.execute(
                "INSERT INTO puzzle_difficulty (username, rapid_rating, rating_estimate) VALUES (?, ?, ?)",
                (scope, rapid_rating, base),
            )
            return base
        estimate = row["rating_estimate"]
        if estimate is None:
            estimate = base
            connection.execute(
                "UPDATE puzzle_difficulty SET rapid_rating = ?, rating_estimate = ? WHERE username = ? COLLATE NOCASE",
                (rapid_rating, base, scope),
            )
            return base
        if row["rapid_rating"] != rapid_rating:
            rebased = max(
                100,
                min(3000, estimate + rapid_rating - row["rapid_rating"]),
            )
            connection.execute("""
                UPDATE puzzle_difficulty
                SET rapid_rating = ?, rating_estimate = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE username = ? COLLATE NOCASE
            """, (rapid_rating, rebased, scope))
            if rebased != estimate:
                connection.execute("""
                    INSERT INTO puzzle_difficulty_history (
                        username, old_rating, new_rating, reason
                    )
                    VALUES (?, ?, ?, 'rapid_rating_changed')
                """, (scope, estimate, rebased))
            return rebased
        return estimate


def get_puzzle_progress(username):
    scope = _scope(username)
    with get_connection() as connection:
        row = connection.execute("""
            SELECT COUNT(*) AS attempts,
                SUM(correct) AS correct,
                AVG(correct) AS accuracy,
                AVG(response_ms) AS avg_response_ms,
                MAX(attempted_at) AS last_attempted_at,
                COUNT(DISTINCT session_id) AS sessions
            FROM puzzle_attempts
            WHERE username = ? COLLATE NOCASE
        """, (scope,)).fetchone()
    return {
        "attempts": row["attempts"],
        "correct": row["correct"] or 0,
        "incorrect": row["attempts"] - (row["correct"] or 0),
        "accuracy": row["accuracy"] or 0,
        "avg_response_ms": row["avg_response_ms"],
        "last_attempted_at": row["last_attempted_at"],
        "sessions": row["sessions"],
    }


def get_puzzle_attempt_history(username, limit=20):
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT puzzle_id, correct, response_ms, attempted_at
            FROM puzzle_attempts
            WHERE username = ? COLLATE NOCASE
            ORDER BY id DESC LIMIT ?
        """, (_scope(username), max(1, min(int(limit), 200)))).fetchall()
    return [dict(row) for row in rows]


def get_puzzle_difficulty_history(username, limit=20):
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT old_rating, new_rating, reason, updated_at
            FROM puzzle_difficulty_history
            WHERE username = ? COLLATE NOCASE
            ORDER BY id DESC LIMIT ?
        """, (_scope(username), max(1, min(int(limit), 200)))).fetchall()
    return [dict(row) for row in rows]


def get_puzzle_preferences(username):
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM puzzle_preferences WHERE username = ? COLLATE NOCASE",
            (_scope(username),),
        ).fetchone()
    return (
        dict(row)
        if row
        else {"theme": None, "one_move_only": 0, "show_themes": 1}
    )


def save_puzzle_preferences(username, *, theme, one_move_only, show_themes):
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO puzzle_preferences (
                username, theme, one_move_only, show_themes
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                theme = excluded.theme,
                one_move_only = excluded.one_move_only,
                show_themes = excluded.show_themes
        """, (
            _scope(username),
            theme,
            int(one_move_only),
            int(show_themes),
        ))


def elapsed_ms(started):
    return max(0, int((time.monotonic() - started) * 1000))


def now_utc():
    return datetime.now(timezone.utc).isoformat()
