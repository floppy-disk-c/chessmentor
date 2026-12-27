import csv
import io
from pathlib import Path

import chess
import pytest
import zstandard

from core.puzzle_training import (
    PuzzleAttempt,
    choose_puzzle,
    download_lichess_puzzles,
    get_puzzle_count,
    get_puzzle_preferences,
    get_puzzle_progress,
    get_puzzle_target_rating,
    import_puzzle_file,
    list_puzzle_themes,
    record_puzzle_attempt,
    save_puzzle_preferences,
)
from database import db


FIELDS = (
    "PuzzleId",
    "FEN",
    "Moves",
    "Rating",
    "RatingDeviation",
    "Popularity",
    "NbPlays",
    "Themes",
    "GameUrl",
)


def _row(puzzle_id, moves, themes="fork mateIn1", fen=chess.STARTING_FEN):
    return {
        "PuzzleId": puzzle_id,
        "FEN": fen,
        "Moves": moves,
        "Rating": "1500",
        "RatingDeviation": "60",
        "Popularity": "90",
        "NbPlays": "200",
        "Themes": themes,
        "GameUrl": f"https://lichess.org/{puzzle_id}",
    }


def _attempt_input(puzzle_id, moves, *, fen=chess.STARTING_FEN, original_fields):
    row = _row(puzzle_id, moves, fen=fen)
    if original_fields:
        return row
    return {
        "puzzle_id": row["PuzzleId"],
        "fen": row["FEN"],
        "moves": row["Moves"],
    }


def _write_zst(path, rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    path.write_bytes(
        zstandard.ZstdCompressor().compress(buffer.getvalue().encode("utf-8"))
    )


def _init_test_db(monkeypatch, directory):
    data_directory = Path(directory)
    monkeypatch.setattr(db, "DATABASE_PATH", data_directory / "test.db")
    monkeypatch.setattr(db, "DATA_DIR", data_directory)
    db.init_database()


def test_streaming_import_resumes_after_committed_batch_and_deduplicates(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    source = tmp_path / "puzzles.csv.zst"
    _write_zst(source, [
        _row("one", "e2e4 e7e5"),
        _row("long", "e2e4 e7e5 g1f3 b8c6", "pin"),
        _row("invalid", "e2e5 e7e6"),
        _row("bad-fen", "e2e4 e7e5", fen="not a FEN"),
    ])

    first = import_puzzle_file(source, batch_size=1, max_rows=1)
    assert first["processed_rows"] == 1
    assert first["status"] == "in_progress"
    resumed = import_puzzle_file(source, batch_size=1)
    assert resumed["processed_rows"] == 4
    assert resumed["imported_count"] == 2
    assert resumed["error_count"] == 2
    assert resumed["status"] == "completed"

    assert get_puzzle_count() == 2
    assert get_puzzle_count(one_move_only=True) == 1
    assert get_puzzle_count("fork") == 1
    assert get_puzzle_count("pin") == 1
    assert {"fork", "pin", "mateIn1"}.issubset(set(list_puzzle_themes()))
    with db.get_connection() as connection:
        stored = connection.execute(
            "SELECT puzzle_id, moves, themes, game_url FROM puzzles ORDER BY puzzle_id"
        ).fetchall()
        errors = connection.execute(
            "SELECT puzzle_id, error FROM puzzle_import_errors"
        ).fetchall()
    assert [(row["puzzle_id"], row["moves"]) for row in stored] == [
        ("long", "e2e4 e7e5 g1f3 b8c6"),
        ("one", "e2e4 e7e5"),
    ]
    assert stored[1]["themes"] == "fork mateIn1"
    assert stored[1]["game_url"] == "https://lichess.org/one"
    assert errors[0]["puzzle_id"] == "invalid"

    second_source = tmp_path / "copy.csv.zst"
    changed = _row("one", "e2e4 e7e5", "pin")
    changed["Rating"] = "1600"
    _write_zst(second_source, [changed])
    assert import_puzzle_file(second_source)["imported_count"] == 0
    assert get_puzzle_count() == 2
    assert get_puzzle_count("fork") == 0
    with db.get_connection() as connection:
        updated = connection.execute(
            "SELECT rating, themes FROM puzzles WHERE puzzle_id = 'one'"
        ).fetchone()
    assert (updated["rating"], updated["themes"]) == (1600, "pin")
    db.init_database()
    assert get_puzzle_count() == 2


@pytest.mark.parametrize("original_fields", [False, True])
def test_puzzle_attempt_automatically_plays_setup_and_opponent_replies(
    original_fields,
):
    puzzle = _attempt_input(
        "multi",
        "e2e4 e7e5 g1f3 b8c6",
        original_fields=original_fields,
    )
    attempt = PuzzleAttempt.start(puzzle)
    assert attempt.puzzle_id == "multi"
    assert attempt.board.piece_at(chess.E4).symbol() == "P"

    wrong = attempt.submit("e7e6")
    assert not wrong["correct"]
    assert attempt.board.piece_at(chess.E5) is None

    answer = attempt.submit("e7e5")
    assert answer["correct"]
    assert not answer["complete"]
    assert attempt.board.piece_at(chess.F3).symbol() == "N"
    final = attempt.submit("b8c6")
    assert final["correct"] and final["complete"]


@pytest.mark.parametrize("original_fields", [False, True])
@pytest.mark.parametrize(
    ("fen", "moves"),
    [
        ("not a FEN", "e2e4 e7e5"),
        (chess.STARTING_FEN, "e2e5 e7e6"),
    ],
)
def test_puzzle_attempt_input_formats_keep_fen_and_uci_validation(
    original_fields, fen, moves
):
    puzzle = _attempt_input(
        "invalid",
        moves,
        fen=fen,
        original_fields=original_fields,
    )
    with pytest.raises(ValueError):
        PuzzleAttempt.start(puzzle)


def test_one_move_puzzle_collection_and_adaptive_rating_are_separate(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    source = tmp_path / "puzzles.csv.zst"
    _write_zst(source, [
        _row("one", "e2e4 e7e5"),
        _row("long", "e2e4 e7e5 g1f3 b8c6"),
    ])
    import_puzzle_file(source)
    assert choose_puzzle(1500, one_move_only=True)["puzzle_id"] == "one"
    assert choose_puzzle(1500, one_move_only=False)["puzzle_id"] in {
        "one",
        "long",
    }

    initial = get_puzzle_target_rating("Alice", 1300)
    assert initial == 1500
    for _ in range(3):
        record_puzzle_attempt("Alice", "session-a", "one", True, 1000)
    adapted = get_puzzle_target_rating("Alice", 1300)
    assert adapted > initial
    rebased = get_puzzle_target_rating("Alice", 1400)
    assert rebased == adapted + 100
    progress = get_puzzle_progress("Alice")
    assert progress["attempts"] == 3
    assert progress["sessions"] == 1
    assert progress["accuracy"] == 1
    assert get_puzzle_target_rating("Bob", 1300) == 1500
    save_puzzle_preferences(
        "Alice",
        theme="fork",
        one_move_only=True,
        show_themes=False,
    )
    db.init_database()
    assert get_puzzle_preferences("Alice") == {
        "username": "Alice",
        "theme": "fork",
        "one_move_only": 1,
        "show_themes": 0,
    }
    assert get_puzzle_preferences("Bob")["theme"] is None
    with db.get_connection() as connection:
        history = connection.execute(
            "SELECT old_rating, new_rating, reason FROM puzzle_difficulty_history ORDER BY id"
        ).fetchall()
    assert len(history) == 4
    assert history[-1]["reason"] == "rapid_rating_changed"


def test_official_dataset_download_resumes_partial_file(tmp_path, monkeypatch):
    destination = tmp_path / "lichess.csv.zst"
    partial = destination.with_suffix(".zst.part")
    partial.write_bytes(b"first")
    seen = {}

    class Response:
        status_code = 206
        headers = {"Content-Range": "bytes 5-9/10"}
        exception = None

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            self.exception = (exc_type, exc_value, traceback)
            return None

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            assert chunk_size == 1024 * 1024
            yield b"tail!"

    def fake_get(url, *, headers, stream, timeout):
        seen.update(url=url, headers=headers, stream=stream, timeout=timeout)
        return Response()

    monkeypatch.setattr("core.puzzle_training.requests.get", fake_get)
    download_lichess_puzzles(destination)
    assert destination.read_bytes() == b"firsttail!"
    assert seen["headers"]["Range"] == "bytes=5-"
    assert seen["stream"]
