import hashlib
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

import chess
import chess.pgn
import requests

from database.db import get_connection


LICHESS_API = "https://lichess.org/api/study"
STARTER_DATA = Path(__file__).resolve().parents[1] / "data" / "opening_starters.json"


def _scope(username):
    return str(username or "__local__").strip() or "__local__"


def seed_starter_repertoire(username):
    """Install original starter studies once and enable them for this account."""
    with STARTER_DATA.open(encoding="utf-8") as source:
        openings = json.load(source)
    scope = _scope(username)
    inserted = 0
    with get_connection() as connection:
        for opening in openings:
            study_id = opening["study_id"]
            pgn_text = opening["pgn"]
            games = _read_games(pgn_text)
            if len(games) != 1:
                raise ValueError(f"Starter {study_id} must have one chapter")
            source_version = "sha256:" + hashlib.sha256(
                pgn_text.encode("utf-8")
            ).hexdigest()
            cursor = connection.execute("""
                INSERT OR IGNORE INTO opening_studies (
                    study_id, opening_name, study_name, author, source_url,
                    license_info, permission_status, source_version, reviewed
                )
                VALUES (?, ?, ?, 'ChessMentor', '', 'Original ChessMentor content',
                    'original', ?, 1)
            """, (
                study_id,
                opening["opening_name"],
                "ChessMentor Beginner Starter",
                source_version,
            ))
            inserted += cursor.rowcount
            game = games[0]
            chapter_id = "main"
            connection.execute("""
                INSERT OR IGNORE INTO opening_chapters (
                    study_id, chapter_id, chapter_name, eco, pgn
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                study_id,
                chapter_id,
                "Main lines and alternatives",
                game.headers.get("ECO"),
                _dump_game(game),
            ))
            positions = []
            for position in opening["practice_positions"]:
                board = chess.Board()
                for uci in position["moves"]:
                    move = chess.Move.from_uci(uci)
                    if move not in board.legal_moves:
                        raise ValueError(
                            f"Illegal starter practice move in {study_id}: {uci}"
                        )
                    board.push(move)
                positions.append({
                    "fen": board.fen(),
                    "prompt": position["prompt"],
                })
            connection.execute("""
                INSERT OR IGNORE INTO opening_starter_content (
                    study_id, side, explanation, plans_json,
                    practice_positions_json
                )
                VALUES (?, ?, ?, ?, ?)
            """, (
                study_id,
                opening["side"],
                opening["explanation"],
                json.dumps(opening["plans"]),
                json.dumps(positions),
            ))
            connection.execute("""
                INSERT OR IGNORE INTO opening_starter_preferences (
                    username, study_id, enabled
                )
                VALUES (?, ?, 1)
            """, (scope, study_id))
    return inserted


def list_starter_openings(username, *, side=None, include_disabled=False):
    conditions = ["p.username = ? COLLATE NOCASE"]
    parameters = [_scope(username)]
    if side is not None:
        if side not in {"white", "black"}:
            raise ValueError("Starter side must be white or black")
        conditions.append("c.side = ?")
        parameters.append(side)
    if not include_disabled:
        conditions.append("p.enabled = 1")
    with get_connection() as connection:
        rows = connection.execute(f"""
            SELECT s.study_id, s.opening_name, c.side, c.explanation,
                c.plans_json, c.practice_positions_json, p.enabled
            FROM opening_studies s
            JOIN opening_starter_content c ON c.study_id = s.study_id
            JOIN opening_starter_preferences p ON p.study_id = s.study_id
            WHERE {' AND '.join(conditions)}
            ORDER BY c.side, s.opening_name COLLATE NOCASE
        """, parameters).fetchall()
    result = []
    for row in rows:
        opening = dict(row)
        opening["plans"] = json.loads(opening.pop("plans_json"))
        opening["practice_positions"] = json.loads(
            opening.pop("practice_positions_json")
        )
        opening["enabled"] = bool(opening["enabled"])
        result.append(opening)
    return result


def set_starter_opening_enabled(username, study_id, enabled):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE opening_starter_preferences SET enabled = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE username = ? COLLATE NOCASE AND study_id = ?
        """, (int(bool(enabled)), _scope(username), study_id))
    if not cursor.rowcount:
        raise ValueError("Starter opening is not available for this account")


def get_starter_content(study_id):
    with get_connection() as connection:
        row = connection.execute("""
            SELECT side, explanation, plans_json, practice_positions_json
            FROM opening_starter_content WHERE study_id = ?
        """, (study_id,)).fetchone()
    if row is None:
        return None
    return {
        "side": row["side"],
        "explanation": row["explanation"],
        "plans": json.loads(row["plans_json"]),
        "practice_positions": json.loads(row["practice_positions_json"]),
    }


def _study_id(value):
    match = re.search(r"(?:lichess\.org/)?(?:study/)?([A-Za-z0-9]{8})", value)
    if not match:
        raise ValueError("Enter a Lichess study ID or study URL")
    return match.group(1)


def _chapter_id_from_url(value, study_id):
    match = re.search(
        rf"(?:lichess\.org/)?(?:study/)?{re.escape(study_id)}/([A-Za-z0-9]+)",
        value,
    )
    return match.group(1) if match else None


def fetch_lichess_study(study_id, chapter_id=None, *, timeout=30):
    original_value = study_id
    study_id = _study_id(study_id)
    chapter_id = chapter_id or _chapter_id_from_url(original_value, study_id)
    endpoint = (
        f"{LICHESS_API}/{study_id}/{chapter_id}.pgn"
        if chapter_id
        else f"{LICHESS_API}/{study_id}.pgn"
    )
    response = requests.get(
        endpoint,
        params={"comments": "true", "variations": "true"},
        headers={"User-Agent": "ChessMentor/1.0"},
        timeout=timeout,
    )
    response.raise_for_status()
    source_url = f"https://lichess.org/study/{study_id}"
    if chapter_id:
        source_url += f"/{chapter_id}"
    return response.text, source_url


def _read_games(pgn_text):
    if not pgn_text.strip():
        raise ValueError("The study export is empty")
    stream = io.StringIO(pgn_text)
    games = []
    while True:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        if game.errors:
            raise ValueError(f"Invalid PGN chapter: {game.errors[0]}")
        _validate_tree(game)
        games.append(game)
    if not games:
        raise ValueError("The study export does not contain a valid PGN game")
    return games


def _validate_tree(node):
    board = node.board()
    for child in node.variations:
        if child.move not in board.legal_moves:
            raise ValueError("PGN contains an illegal move in a variation")
        _validate_tree(child)


def _chapter_id(game, study_id, index):
    site = game.headers.get("Site", "")
    match = re.search(rf"{re.escape(study_id)}/([A-Za-z0-9]+)", site)
    return match.group(1) if match else f"chapter-{index:03d}"


def import_lichess_study(
    study_id,
    opening_name,
    pgn_text,
    *,
    study_name=None,
    author=None,
    source_url=None,
    license_info=None,
    permission_status=None,
    reviewed=None,
):
    """Store a user-selected study and its original PGN for local use."""
    study_id = _study_id(study_id)
    opening_name = opening_name.strip()
    if not opening_name:
        raise ValueError("Opening name is required")
    games = _read_games(pgn_text)
    study_name = (study_name or "").strip() or f"Lichess study {study_id}"
    source_url = source_url or f"https://lichess.org/study/{study_id}"
    author = author or next(
        (game.headers.get("Annotator") for game in games
         if game.headers.get("Annotator")),
        None,
    )
    chapters = []
    for index, game in enumerate(games, start=1):
        source_chapter = (
            _chapter_id_from_url(source_url, study_id) if source_url else None
        )
        chapters.append({
            "chapter_id": (
                source_chapter
                if source_chapter and len(games) == 1
                else _chapter_id(game, study_id, index)
            ),
            "chapter_name": (
                game.headers.get("ChapterName")
                or game.headers.get("Round")
                or game.headers.get("Event")
                or f"Chapter {index}"
            ),
            "eco": game.headers.get("ECO"),
            "pgn": _dump_game(game),
        })

    source_version = "sha256:" + hashlib.sha256(
        "\n\n".join(chapter["pgn"] for chapter in chapters).encode("utf-8")
    ).hexdigest()
    with get_connection() as connection:
        existing = connection.execute(
            "SELECT * FROM opening_studies WHERE study_id = ?",
            (study_id,),
        ).fetchone()
        content_changed = (
            existing is not None
            and existing["source_version"] != source_version
        )
        if existing:
            author = author or existing["author"]
            license_info = license_info or (
                None if content_changed else existing["license_info"]
            )
        if permission_status is None:
            permission_status = (
                "personal_only"
                if content_changed or existing is None
                else existing["permission_status"]
            )
        if permission_status not in {
            "personal_only",
            "redistribution_permitted",
        }:
            raise ValueError("Unsupported study permission status")
        if permission_status == "redistribution_permitted" and not license_info:
            raise ValueError(
                "Redistribution permission must include its license or basis"
            )
        reviewed_value = (
            int(reviewed)
            if reviewed is not None
            else (
                0
                if content_changed or existing is None
                else existing["reviewed"]
            )
        )
        connection.execute("""
            INSERT INTO opening_studies (
                study_id, opening_name, study_name, author, source_url,
                license_info, permission_status, source_version, reviewed
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(study_id) DO UPDATE SET
                opening_name = excluded.opening_name,
                study_name = excluded.study_name,
                author = excluded.author,
                source_url = excluded.source_url,
                license_info = excluded.license_info,
                permission_status = excluded.permission_status,
                source_version = excluded.source_version,
                reviewed = excluded.reviewed
        """, (
            study_id,
            opening_name,
            study_name,
            author,
            source_url,
            license_info,
            permission_status,
            source_version,
            reviewed_value,
        ))
        for chapter in chapters:
            connection.execute("""
                INSERT INTO opening_chapters (
                    study_id, chapter_id, chapter_name, eco, pgn
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(study_id, chapter_id) DO UPDATE SET
                    chapter_name = excluded.chapter_name,
                    eco = excluded.eco,
                    pgn = excluded.pgn
            """, (
                study_id,
                chapter["chapter_id"],
                chapter["chapter_name"],
                chapter["eco"],
                chapter["pgn"],
            ))
    return study_id, len(chapters)


def _dump_game(game):
    exporter = chess.pgn.StringExporter(
        headers=True,
        variations=True,
        comments=True,
    )
    return game.accept(exporter)


def build_variation_tree(pgn_text):
    """Return all source moves, annotations, and alternatives without synthesis."""
    game = _read_games(pgn_text)[0]

    def convert(node, parent_board):
        result = {
            "move": None,
            "uci": None,
            "san": None,
            "fen": parent_board.fen(),
            "comment": node.comment or "",
            "nags": sorted(node.nags),
            "children": [],
        }
        for index, child in enumerate(node.variations):
            board = parent_board.copy()
            san = board.san(child.move)
            board.push(child.move)
            converted = convert(child, board)
            converted.update({
                "move": child.move.uci(),
                "uci": child.move.uci(),
                "san": san,
                "fen": board.fen(),
                "mainline": index == 0,
            })
            result["children"].append(converted)
        return result

    return convert(game, game.board())


def list_variation_lines(pgn_text):
    tree = build_variation_tree(pgn_text)
    lines = []

    def walk(node, path, moves):
        if not node["children"]:
            if moves:
                move_digest = hashlib.sha256(
                    " ".join(moves).encode("ascii")
                ).hexdigest()[:12]
                lines.append({
                    "variation_key": (
                        f"{'.'.join(map(str, path)) or 'mainline'}:{move_digest}"
                    ),
                    "path": list(path),
                    "moves": list(moves),
                    "start_fen": tree["fen"],
                })
            return
        for index, child in enumerate(node["children"]):
            walk(child, [*path, index], [*moves, child["uci"]])

    walk(tree, [], [])
    return lines


def get_documented_move_options(pgn_text, path):
    tree = build_variation_tree(pgn_text)
    node = tree
    for branch_index in path:
        if branch_index < 0 or branch_index >= len(node["children"]):
            raise ValueError("Variation path is not present in the source study")
        node = node["children"][branch_index]
    return [
        {
            "branch_index": index,
            "uci": child["uci"],
            "san": child["san"],
            "comment": child["comment"],
            "fen": child["fen"],
        }
        for index, child in enumerate(node["children"])
    ]


def validate_documented_move(pgn_text, path, played_uci):
    options = get_documented_move_options(pgn_text, path)
    matching = next(
        (option for option in options if option["uci"] == played_uci),
        None,
    )
    return {
        "correct": matching is not None,
        "move": matching,
        "alternatives": options,
    }


def position_for_path(pgn_text, path):
    game = _read_games(pgn_text)[0]
    board = game.board()
    node = game
    for branch_index in path:
        if not isinstance(branch_index, int) or not 0 <= branch_index < len(
            node.variations
        ):
            raise ValueError("Variation path is not present in the source study")
        node = node.variations[branch_index]
        board.push(node.move)
    return board


def validate_repertoire_move(pgn_text, path, fen, played_uci):
    expected_board = position_for_path(pgn_text, path)
    if not isinstance(fen, str):
        return {"status": "illegal_position", "fen": expected_board.fen()}
    try:
        board = chess.Board(fen)
        if not board.is_valid():
            return {"status": "illegal_position", "fen": expected_board.fen()}
    except (TypeError, ValueError):
        return {"status": "illegal_position", "fen": expected_board.fen()}
    if board.fen() != expected_board.fen():
        return {"status": "stale_position", "fen": expected_board.fen()}
    try:
        move = chess.Move.from_uci(played_uci)
    except (TypeError, ValueError):
        return {"status": "illegal_move", "fen": board.fen()}
    if move not in board.legal_moves:
        return {"status": "illegal_move", "fen": board.fen()}
    options = get_documented_move_options(pgn_text, path)
    matching = next((option for option in options if option["uci"] == move.uci()), None)
    board.push(move)
    if matching is None:
        return {
            "status": "not_covered",
            "fen": board.fen(),
            "move": move.uci(),
            "alternatives": options,
        }
    return {
        "status": "matched",
        "fen": board.fen(),
        "move": matching,
        "path": [*path, matching["branch_index"]],
        "alternatives": options,
    }


def advance_opponent_mainline(pgn_text, path, fen, user_side):
    if user_side not in {"white", "black"}:
        raise ValueError("Practice side must be white or black")
    board = chess.Board(fen)
    moves = []
    current_path = list(path)
    user_color = chess.WHITE if user_side == "white" else chess.BLACK
    while board.turn != user_color:
        options = get_documented_move_options(pgn_text, current_path)
        if not options:
            break
        response = options[0]
        board.push_uci(response["uci"])
        current_path.append(response["branch_index"])
        moves.append(response)
    return {"fen": board.fen(), "path": current_path, "moves": moves}


def get_opening_practice_session(username, study_id, chapter_id):
    with get_connection() as connection:
        row = connection.execute("""
            SELECT * FROM opening_practice_sessions
            WHERE username = ? COLLATE NOCASE AND study_id = ?
                AND chapter_id = ? AND status = 'active'
            ORDER BY updated_at DESC, rowid DESC LIMIT 1
        """, (_scope(username), study_id, chapter_id)).fetchone()
    if row is None:
        return None
    session = dict(row)
    session["node_path"] = json.loads(session.pop("node_path_json"))
    session["completed_positions"] = json.loads(
        session.pop("completed_positions_json")
    )
    session["state"] = json.loads(session.pop("state_json"))
    return session


def save_opening_practice_session(
    username,
    session_id,
    study_id,
    chapter_id,
    side,
    mode,
    node_path,
    fen,
    completed_positions,
    state,
    *,
    status="active",
):
    if side not in {"white", "black"}:
        raise ValueError("Practice side must be white or black")
    if mode not in {"guided", "test"}:
        raise ValueError("Practice mode must be guided or test")
    if status not in {"active", "completed"}:
        raise ValueError("Practice status must be active or completed")
    if not isinstance(node_path, list) or not isinstance(completed_positions, list):
        raise ValueError("Practice path and completed positions must be lists")
    if not isinstance(state, dict):
        raise ValueError("Practice state must be an object")
    board = chess.Board(fen)
    if not board.is_valid():
        raise ValueError("Practice session FEN is invalid")
    with get_connection() as connection:
        chapter = connection.execute("""
            SELECT pgn FROM opening_chapters
            WHERE study_id = ? AND chapter_id = ?
        """, (study_id, chapter_id)).fetchone()
        if chapter is None:
            raise ValueError("Practice chapter is not available")
        position_for_path(chapter["pgn"], node_path)
        connection.execute("""
            INSERT INTO opening_practice_sessions (
                username, session_id, study_id, chapter_id, side, mode,
                node_path_json, fen, completed_positions_json, state_json,
                status, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(username, session_id) DO UPDATE SET
                study_id = excluded.study_id,
                chapter_id = excluded.chapter_id,
                side = excluded.side,
                mode = excluded.mode,
                node_path_json = excluded.node_path_json,
                fen = excluded.fen,
                completed_positions_json = excluded.completed_positions_json,
                state_json = excluded.state_json,
                status = excluded.status,
                updated_at = CURRENT_TIMESTAMP
        """, (
            _scope(username),
            session_id,
            study_id,
            chapter_id,
            side,
            mode,
            json.dumps(node_path),
            board.fen(),
            json.dumps(completed_positions),
            json.dumps(state),
            status,
        ))


def list_opening_studies(*, reviewed_only=False):
    query = """
        SELECT s.*, COUNT(c.chapter_id) AS chapter_count
        FROM opening_studies s
        LEFT JOIN opening_chapters c ON c.study_id = s.study_id
    """
    if reviewed_only:
        query += " WHERE s.reviewed = 1"
    query += " GROUP BY s.study_id ORDER BY s.opening_name COLLATE NOCASE"
    with get_connection() as connection:
        return [dict(row) for row in connection.execute(query)]


def create_opening_curriculum(name, study_ids):
    name = name.strip()
    study_ids = list(dict.fromkeys(study_ids))
    if not name or not study_ids:
        raise ValueError("A curriculum name and at least one study are required")
    curriculum_id = str(uuid.uuid4())
    with get_connection() as connection:
        placeholders = ",".join("?" for _ in study_ids)
        studies = connection.execute(
            f"""
                SELECT study_id, reviewed FROM opening_studies
                WHERE study_id IN ({placeholders})
            """,
            study_ids,
        ).fetchall()
        if len(studies) != len(study_ids):
            raise ValueError("One or more selected studies do not exist")
        if any(not study["reviewed"] for study in studies):
            raise ValueError("Only quality-reviewed studies can be grouped")
        connection.execute(
            "INSERT INTO opening_curricula (curriculum_id, name) VALUES (?, ?)",
            (curriculum_id, name),
        )
        connection.executemany("""
            INSERT INTO opening_curriculum_studies (curriculum_id, study_id)
            VALUES (?, ?)
        """, [(curriculum_id, study_id) for study_id in study_ids])
    return curriculum_id


def list_opening_curricula():
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute("""
                SELECT c.*, COUNT(cs.study_id) AS study_count
                FROM opening_curricula c
                LEFT JOIN opening_curriculum_studies cs
                    ON cs.curriculum_id = c.curriculum_id
                GROUP BY c.curriculum_id
                ORDER BY c.name COLLATE NOCASE
            """)
        ]


def get_curriculum_studies(curriculum_id):
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute("""
                SELECT s.* FROM opening_studies s
                JOIN opening_curriculum_studies cs
                    ON cs.study_id = s.study_id
                WHERE cs.curriculum_id = ?
                ORDER BY s.opening_name COLLATE NOCASE, s.study_name COLLATE NOCASE
            """, (curriculum_id,))
        ]


def get_curriculum_variation_groups(curriculum_id):
    groups = {}
    for study in get_curriculum_studies(curriculum_id):
        for chapter in get_opening_chapters(study["study_id"]):
            for line in list_variation_lines(chapter["pgn"]):
                group_key = (
                    f"{line['start_fen']}|{' '.join(line['moves'])}"
                )
                group = groups.setdefault(group_key, {
                    "moves": line["moves"],
                    "start_fen": line["start_fen"],
                    "sources": [],
                })
                group["sources"].append({
                    "study_id": study["study_id"],
                    "study_name": study["study_name"],
                    "opening_name": study["opening_name"],
                    "chapter_id": chapter["chapter_id"],
                    "chapter_name": chapter["chapter_name"],
                    "source_url": study["source_url"],
                    "variation_key": line["variation_key"],
                })
    return list(groups.values())


def get_opening_chapters(study_id):
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute("""
                SELECT * FROM opening_chapters
                WHERE study_id = ? ORDER BY chapter_id
            """, (study_id,))
        ]


def is_chapter_bookmarked(username, study_id, chapter_id):
    with get_connection() as connection:
        bookmark = connection.execute("""
            SELECT 1 FROM opening_bookmarks
            WHERE username = ? COLLATE NOCASE
                AND study_id = ? AND chapter_id = ?
        """, (_scope(username), study_id, chapter_id)).fetchone()
    return bookmark is not None


def set_chapter_bookmarked(username, study_id, chapter_id, bookmarked):
    with get_connection() as connection:
        if bookmarked:
            connection.execute("""
                INSERT OR IGNORE INTO opening_bookmarks (
                    username, study_id, chapter_id
                )
                VALUES (?, ?, ?)
            """, (_scope(username), study_id, chapter_id))
        else:
            connection.execute("""
                DELETE FROM opening_bookmarks
                WHERE username = ? COLLATE NOCASE
                    AND study_id = ? AND chapter_id = ?
            """, (_scope(username), study_id, chapter_id))


def set_study_reviewed(study_id, reviewed):
    with get_connection() as connection:
        cursor = connection.execute(
            "UPDATE opening_studies SET reviewed = ? WHERE study_id = ?",
            (int(reviewed), study_id),
        )
    if not cursor.rowcount:
        raise ValueError("Study does not exist")


def mark_theory_complete(username, study_id, chapter_id, variation_key):
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO opening_theory_progress (
                username, study_id, chapter_id, variation_key
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(username, study_id, chapter_id, variation_key)
            DO UPDATE SET completed_at = CURRENT_TIMESTAMP
        """, (
            _scope(username),
            study_id,
            chapter_id,
            variation_key,
        ))


def is_theory_complete(username, study_id, chapter_id, variation_key):
    with get_connection() as connection:
        row = connection.execute("""
            SELECT 1 FROM opening_theory_progress
            WHERE username = ? COLLATE NOCASE AND study_id = ?
                AND chapter_id = ? AND variation_key = ?
        """, (_scope(username), study_id, chapter_id, variation_key)).fetchone()
    return row is not None


def record_opening_attempt(
    username,
    session_id,
    study_id,
    chapter_id,
    variation_key,
    ply,
    expected_uci,
    played_uci,
    response_ms,
):
    if response_ms < 0:
        raise ValueError("Response time cannot be negative")
    scope = _scope(username)
    correct = played_uci in expected_uci.split("|")
    with get_connection() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO opening_sessions (username, session_id) VALUES (?, ?)",
            (scope, session_id),
        )
        connection.execute("""
            INSERT INTO opening_attempts (
                username, session_id, study_id, chapter_id, variation_key, ply,
                expected_uci, played_uci, correct, response_ms
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            scope,
            session_id,
            study_id,
            chapter_id,
            variation_key,
            ply,
            expected_uci,
            played_uci,
            int(correct),
            response_ms,
        ))
        _update_review_schedule(
            connection, scope, study_id, chapter_id, variation_key, correct
        )
    return correct


def _update_review_schedule(connection, username, study_id, chapter_id, variation_key, correct):
    row = connection.execute("""
        SELECT interval_days, due_at FROM opening_review_schedule
        WHERE username = ? COLLATE NOCASE AND study_id = ? AND chapter_id = ?
            AND variation_key = ?
    """, (username, study_id, chapter_id, variation_key)).fetchone()
    now = datetime.now(timezone.utc)
    if correct and row and row["due_at"]:
        prior_due = datetime.fromisoformat(row["due_at"].replace("Z", "+00:00"))
        if prior_due > now:
            return
    next_interval = min(30, row["interval_days"] * 2) if correct and row else 1
    due = (now + timedelta(days=next_interval)).isoformat()
    connection.execute("""
        INSERT INTO opening_review_schedule (
            username, study_id, chapter_id, variation_key, interval_days, due_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(username, study_id, chapter_id, variation_key) DO UPDATE SET
            interval_days = excluded.interval_days,
            due_at = excluded.due_at,
            updated_at = CURRENT_TIMESTAMP
    """, (username, study_id, chapter_id, variation_key, next_interval, due))


def get_opening_mastery(username, study_id, chapter_id, variation_key):
    scope = _scope(username)
    with get_connection() as connection:
        settings = connection.execute(
            "SELECT * FROM opening_mastery_settings WHERE username = ? COLLATE NOCASE",
            (scope,),
        ).fetchone()
        if settings is None:
            settings = {
                "min_attempts": 20,
                "window_attempts": 20,
                "min_accuracy": 0.9,
                "min_sessions": 3,
                "delayed_recall_hours": 24,
            }
        attempts = connection.execute("""
            SELECT session_id, ply, correct, response_ms, attempted_at
            FROM opening_attempts
            WHERE username = ? COLLATE NOCASE AND study_id = ?
                AND chapter_id = ? AND variation_key = ?
            ORDER BY id DESC
        """, (scope, study_id, chapter_id, variation_key)).fetchall()
        schedule = connection.execute("""
            SELECT interval_days, due_at FROM opening_review_schedule
            WHERE username = ? COLLATE NOCASE AND study_id = ?
                AND chapter_id = ? AND variation_key = ?
        """, (scope, study_id, chapter_id, variation_key)).fetchone()

    total = len(attempts)
    successes = [row for row in attempts if row["correct"]]
    window = attempts[:settings["window_attempts"]]
    accuracy = (
        sum(row["correct"] for row in window) / len(window) if window else 0
    )
    overall_accuracy = (
        sum(row["correct"] for row in attempts) / total if total else 0
    )
    sessions = len({row["session_id"] for row in successes})
    successful_dates_by_ply = {}
    latest_result_by_ply = {}
    for row in attempts:
        latest_result_by_ply.setdefault(row["ply"], row["correct"])
        if row["correct"]:
            successful_dates_by_ply.setdefault(row["ply"], []).append(
                datetime.fromisoformat(
                    row["attempted_at"].replace("Z", "+00:00")
                )
            )
    delayed = any(
        len(dates) >= 2
        and (max(dates) - min(dates)).total_seconds()
        >= settings["delayed_recall_hours"] * 3600
        for dates in successful_dates_by_ply.values()
    )
    unresolved = sum(not correct for correct in latest_result_by_ply.values())
    mastered = (
        total >= settings["min_attempts"]
        and len(window) >= settings["window_attempts"]
        and accuracy >= settings["min_accuracy"]
        and sessions >= settings["min_sessions"]
        and delayed
        and unresolved == 0
    )
    due_at = schedule["due_at"] if schedule else None
    due = bool(
        due_at and datetime.fromisoformat(due_at.replace("Z", "+00:00"))
        <= datetime.now(timezone.utc)
    )
    if mastered and due:
        status = "Revising"
    elif mastered:
        status = "Mastered"
    elif total == 0:
        status = "Not started"
    elif total < settings["min_attempts"]:
        status = "Learning"
    else:
        status = "Practising"
    return {
        "status": status,
        "attempts": total,
        "correct": sum(row["correct"] for row in attempts),
        "incorrect": total - sum(row["correct"] for row in attempts),
        "accuracy": accuracy,
        "overall_accuracy": overall_accuracy,
        "sessions": sessions,
        "delayed_recall": delayed,
        "unresolved_critical_mistakes": unresolved,
        "avg_response_ms": (
            sum(row["response_ms"] for row in attempts) / total if total else None
        ),
        "due_at": due_at,
        "mastered": mastered,
    }


def is_variation_unlocked(username, study_id, chapter_id, lines, index):
    if index <= 0:
        return True
    previous = lines[index - 1]
    return get_opening_mastery(
        username,
        study_id,
        chapter_id,
        previous["variation_key"],
    )["mastered"]


def save_mastery_settings(
    username,
    *,
    min_attempts=20,
    window_attempts=20,
    min_accuracy=0.9,
    min_sessions=3,
    delayed_recall_hours=24,
):
    if (
        min_attempts < 1
        or window_attempts < 1
        or not 0 <= min_accuracy <= 1
        or min_sessions < 1
        or delayed_recall_hours < 0
    ):
        raise ValueError("Mastery criteria are outside valid ranges")
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO opening_mastery_settings (
                username, min_attempts, window_attempts, min_accuracy,
                min_sessions, delayed_recall_hours
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                min_attempts = excluded.min_attempts,
                window_attempts = excluded.window_attempts,
                min_accuracy = excluded.min_accuracy,
                min_sessions = excluded.min_sessions,
                delayed_recall_hours = excluded.delayed_recall_hours
        """, (
            _scope(username),
            min_attempts,
            window_attempts,
            min_accuracy,
            min_sessions,
            delayed_recall_hours,
        ))


def get_mastery_settings(username):
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM opening_mastery_settings WHERE username = ? COLLATE NOCASE",
            (_scope(username),),
        ).fetchone()
    if row is None:
        return {
            "min_attempts": 20,
            "window_attempts": 20,
            "min_accuracy": 0.9,
            "min_sessions": 3,
            "delayed_recall_hours": 24,
        }
    return dict(row)
