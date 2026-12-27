import hashlib
import io
import re
from datetime import datetime, timedelta, timezone
import uuid

import chess
import chess.pgn
import requests

from database.db import get_connection


LICHESS_API = "https://lichess.org/api/study"


def _scope(username):
    return str(username or "__local__").strip() or "__local__"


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
