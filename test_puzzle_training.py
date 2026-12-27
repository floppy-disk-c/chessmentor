import csv
from contextlib import nullcontext
import io
from pathlib import Path

import chess
import pytest
import zstandard

from core import lichess_api
from core.puzzle_training import (
    PuzzleAttempt,
    PuzzleSelectionError,
    choose_puzzle,
    difficulty_for_offset,
    finalize_puzzle_attempt,
    get_lichess_connection,
    get_marked_puzzles,
    get_puzzle_history_entry,
    get_puzzle_rating_preferences,
    get_puzzle_count,
    get_puzzle_preferences,
    get_puzzle_progress,
    get_puzzle_target_rating,
    import_puzzle_file,
    list_puzzle_themes,
    record_puzzle_for_display,
    record_puzzle_attempt,
    save_lichess_connection,
    save_puzzle_preferences,
    save_puzzle_rating_preferences,
    select_lichess_puzzle,
    set_lichess_rating_updates,
    set_lichess_submission_result,
    set_puzzle_marked,
)
from database import db
from ui import puzzle_training as puzzle_ui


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


def _live_puzzle(puzzle_id="live-1", rating=1500, solution=None):
    solution = solution or ["e2e4", "e7e5", "g1f3"]
    return {
        "puzzle_id": puzzle_id,
        "fen": chess.STARTING_FEN,
        "moves": " ".join(solution),
        "solution": solution,
        "solution_only": True,
        "rating": rating,
        "themes": "fork mateIn1",
        "game_url": f"https://lichess.org/{puzzle_id}",
        "source": "lichess_api",
    }


def test_lichess_account_uses_puzzle_perf_and_auth_errors_are_clear(monkeypatch):
    with pytest.raises(lichess_api.LichessAuthenticationError, match="token"):
        lichess_api.get_account("")

    class Response:
        status_code = 200

        def json(self):
            return {
                "id": "alice",
                "username": "Alice",
                "perfs": {
                    "rapid": {"rating": 2100},
                    "puzzle": {"rating": 1634, "rd": 72},
                },
            }

    seen = {}

    def fake_get(url, **kwargs):
        seen.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr(lichess_api.requests, "get", fake_get)
    account = lichess_api.get_account("private-token")
    assert account == {
        "username": "Alice",
        "puzzle_rating": 1634,
        "rating_deviation": 72,
    }
    assert seen["headers"]["Authorization"] == "Bearer private-token"
    assert "ChessMentor" in seen["headers"]["User-Agent"]
    assert seen["timeout"] == lichess_api.REQUEST_TIMEOUT

    class Unauthorized(Response):
        status_code = 401

    monkeypatch.setattr(
        lichess_api.requests,
        "get",
        lambda *args, **kwargs: Unauthorized(),
    )
    with pytest.raises(lichess_api.LichessAuthenticationError, match="rejected"):
        lichess_api.get_account("invalid-token")


def test_lichess_puzzle_response_is_validated_and_normalized():
    response = {
        "game": {"id": "Game1234", "pgn": "1. e4 e5 *"},
        "puzzle": {
            "id": "Puzzle1",
            "rating": 1510,
            "fen": chess.STARTING_FEN,
            "solution": ["e2e4", "e7e5"],
            "themes": ["fork", "short"],
            "initialPly": 0,
        },
    }
    puzzle = lichess_api.parse_next_puzzle(response)
    assert puzzle["puzzle_id"] == "Puzzle1"
    assert puzzle["rating"] == 1510
    assert puzzle["solution"] == ["e2e4", "e7e5"]
    assert puzzle["solution_only"] is True
    assert puzzle["themes"] == "fork short"
    assert puzzle["game_url"] == "https://lichess.org/Game1234"

    response["puzzle"]["solution"] = ["e2e5"]
    with pytest.raises(lichess_api.LichessResponseError, match="illegal"):
        lichess_api.parse_next_puzzle(response)


def test_puzzle_next_uses_official_endpoint_and_can_derive_fen(monkeypatch):
    response_data = {
        "game": {"id": "Game1234", "pgn": "1. e4 e5 *"},
        "puzzle": {
            "id": "NoFen",
            "rating": 1500,
            "initialPly": 2,
            "solution": ["g1f3"],
            "themes": ["opening"],
        },
    }
    seen = {}

    class Response:
        status_code = 200

        def json(self):
            return response_data

    def fake_get(url, **kwargs):
        seen.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr(lichess_api.requests, "get", fake_get)
    puzzle = lichess_api.get_next_puzzle(
        "token", difficulty="harder", theme="fork"
    )
    assert seen["url"] == "https://lichess.org/api/puzzle/next"
    assert seen["params"] == {"difficulty": "harder", "angle": "fork"}
    assert puzzle["fen"] == chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2").fen()


def test_puzzle_api_rate_limit_is_reported_without_response_body(monkeypatch):
    class Response:
        status_code = 429

    monkeypatch.setattr(
        lichess_api.requests,
        "get",
        lambda *args, **kwargs: Response(),
    )
    with pytest.raises(lichess_api.LichessRateLimitError, match="rate limiting"):
        lichess_api.get_account("token")


def test_difficulty_categories_and_token_resolution(monkeypatch):
    assert [difficulty_for_offset(offset) for offset in (-500, -200, 0, 200, 500)] == [
        "easiest", "easier", "normal", "harder", "hardest",
    ]
    monkeypatch.setenv("LICHESS_API_TOKEN", "global-secret")
    monkeypatch.setenv("LICHESS_API_TOKEN_ALICE", "alice-secret")
    assert lichess_api.configured_token("Alice") == "alice-secret"
    assert lichess_api.configured_token("Bob") == "global-secret"
    assert lichess_api.configured_token(
        "Alice", {"lichess": {"tokens": {"alice": "secret-map"}}}
    ) == "alice-secret"
    monkeypatch.delenv("LICHESS_API_TOKEN", raising=False)
    monkeypatch.delenv("LICHESS_API_TOKEN_ALICE", raising=False)

    class MissingSecrets:
        def get(self, key, default=None):
            raise RuntimeError("no secrets file")

    assert lichess_api.configured_token("Alice", MissingSecrets()) == ""


def test_live_puzzle_selection_enforces_rating_window_and_skips_duplicates(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    duplicate = _live_puzzle("seen", 1500)
    assert record_puzzle_for_display("Alice", "old-session", duplicate)
    returned = iter([
        _live_puzzle("too-low", 1300),
        duplicate,
        _live_puzzle("selected", 1580),
    ])
    calls = []

    def fake_next(token, *, difficulty, theme):
        calls.append((token, difficulty, theme))
        return next(returned)

    monkeypatch.setattr("core.puzzle_training.get_next_puzzle", fake_next)
    selected = select_lichess_puzzle(
        "Alice",
        "session-a",
        "token",
        1500,
        accepted_deviation=100,
        theme="fork",
    )
    assert selected["puzzle_id"] == "selected"
    assert calls == [("token", "normal", "fork")] * 3
    assert get_puzzle_history_entry("Alice", "too-low") is None
    assert get_puzzle_history_entry("Alice", "seen") is not None
    assert get_puzzle_history_entry("Bob", "seen") is None
    db.init_database()
    assert get_puzzle_history_entry("Alice", "selected")["source"] == "lichess_api"


def test_live_puzzle_selection_has_a_hard_retry_limit(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    calls = []
    monkeypatch.setattr(
        "core.puzzle_training.get_next_puzzle",
        lambda *args, **kwargs: calls.append(kwargs) or _live_puzzle(
            f"outside-{len(calls)}", 1900
        ),
    )
    with pytest.raises(PuzzleSelectionError, match="after 2 Lichess requests"):
        select_lichess_puzzle(
            "Alice", "session-a", "token", 1500,
            accepted_deviation=100, max_attempts=2,
        )
    assert len(calls) == 2
    assert get_puzzle_history_entry("Alice", "outside-1") is None


def test_live_puzzle_attempt_autoplays_replies_and_finishes(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    puzzle = _live_puzzle()
    record_puzzle_for_display("Alice", "session-a", puzzle)
    attempt = PuzzleAttempt.start(puzzle)
    assert attempt.board.fen() == chess.STARTING_FEN
    assert attempt.submit("e2e4")["correct"]
    assert attempt.board.piece_at(chess.E5).symbol() == "p"
    result = attempt.submit("g1f3")
    assert result["correct"] and result["complete"]
    assert attempt.solution_uci() == ("e2e4", "e7e5", "g1f3")


def test_history_marks_and_account_settings_persist_without_tokens(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    puzzle = _live_puzzle("mark-me")
    assert record_puzzle_for_display("Alice", "session-a", puzzle)
    assert not record_puzzle_for_display("alice", "session-b", puzzle)
    assert set_puzzle_marked("Alice", "mark-me", True)
    assert get_marked_puzzles("Alice")[0]["solution"] == puzzle["solution"]
    db.init_database()
    assert get_marked_puzzles("Alice")[0]["puzzle_id"] == "mark-me"
    assert set_puzzle_marked("Alice", "mark-me", False)
    assert get_marked_puzzles("Alice") == []

    save_lichess_connection("Alice", {
        "username": "lichessAlice",
        "puzzle_rating": 1600,
        "rating_deviation": 55.0,
    })
    set_lichess_rating_updates("Alice", True)
    assert get_lichess_connection("Alice")["rating_updates_enabled"] == 1
    assert get_lichess_connection("Bob") is None
    save_lichess_connection("Alice", {
        "username": "differentLichessUser",
        "puzzle_rating": 1700,
        "rating_deviation": 60.0,
    })
    assert get_lichess_connection("Alice")["rating_updates_enabled"] == 0
    save_puzzle_rating_preferences(
        "Alice", target_offset=150, accepted_deviation=125
    )
    assert get_puzzle_rating_preferences("Alice") == {
        "target_offset": 150,
        "accepted_deviation": 125,
    }
    db.init_database()
    with db.get_connection() as connection:
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(lichess_connections)"
            )
        }
    assert "token" not in columns and "api_token" not in columns


def test_marked_puzzle_analysis_is_only_a_disabled_placeholder(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    record_puzzle_for_display("Alice", "session-a", _live_puzzle("analysis"))
    set_puzzle_marked("Alice", "analysis", True)

    class Column:
        def __init__(self, parent):
            self.parent = parent

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def button(self, label, **kwargs):
            self.parent.buttons.append((label, kwargs))
            return False

    class FakeStreamlit:
        def __init__(self):
            self.buttons = []
            self.markdown_values = []

        def expander(self, *args, **kwargs):
            return nullcontext()

        def caption(self, *args, **kwargs):
            pass

        def markdown(self, value, **kwargs):
            self.markdown_values.append(value)

        def button(self, label, **kwargs):
            self.buttons.append((label, kwargs))
            return False

        def columns(self, count):
            return [Column(self) for _ in range(count)]

        def container(self, **kwargs):
            return nullcontext()

        def info(self, *args, **kwargs):
            pass

    fake = FakeStreamlit()
    monkeypatch.setattr(puzzle_ui, "st", fake)
    puzzle_ui._marked_puzzles_view("Alice")
    assert "**Puzzle Analysis — Coming Soon**" in fake.markdown_values
    analysis_button = next(
        kwargs for label, kwargs in fake.buttons if label == "Analyze puzzle"
    )
    assert analysis_button["disabled"] is True


def test_local_result_survives_failed_lichess_submission(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    record_puzzle_for_display("Alice", "session-a", _live_puzzle("result"))
    assert finalize_puzzle_attempt("Alice", "result", False)
    set_lichess_submission_result(
        "Alice", "result", status="failed", error="Lichess unavailable"
    )
    entry = get_puzzle_history_entry("Alice", "result")
    assert entry["attempt_result"] == 0
    assert entry["submission_status"] == "failed"
    assert entry["submission_error"] == "Lichess unavailable"


def test_lichess_result_submission_sends_explicit_rated_choice(monkeypatch):
    seen = {}

    class Response:
        status_code = 200

        def json(self):
            return {
                "rounds": [{"id": "submitted", "win": True, "ratingDiff": 8}],
                "glicko": {"rating": 1608, "deviation": 50.0},
            }

    def fake_post(url, **kwargs):
        seen.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr(lichess_api.requests, "post", fake_post)
    result = lichess_api.submit_puzzle_result(
        "token", "submitted", True, rated=True
    )
    assert seen["url"].endswith("/puzzle/batch/mix")
    assert seen["json"] == {
        "solutions": [{"id": "submitted", "win": True, "rated": True}],
    }
    assert result == {"rating_diff": 8, "rating": 1608, "deviation": 50.0}

    lichess_api.submit_puzzle_result("token", "practice", False, rated=False)
    assert seen["json"]["solutions"][0] == {
        "id": "practice", "win": False, "rated": False,
    }
