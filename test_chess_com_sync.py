from datetime import datetime, timedelta, timezone
import threading
from unittest.mock import patch

import pytest
import requests

from core import chess_com_sync
from core.chess_com import (
    ChessComRateLimitError,
    _get_json,
    get_current_rapid_rating,
)
from database import db


class _Response:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self):
        return self._payload


@pytest.fixture
def temporary_database(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "sync.sqlite")
    db.init_database()
    return tmp_path


def test_pubapi_cache_obeys_max_age_and_sends_both_validators(
    temporary_database,
    monkeypatch,
):
    url = "https://api.chess.com/pub/player/alice/stats"
    first = _Response(
        200,
        {"chess_rapid": {"last": {"rating": 1420}}},
        {
            "Cache-Control": "public, max-age=0",
            "ETag": 'W/"rapid-v1"',
            "Last-Modified": "Sat, 26 Dec 2026 10:00:00 GMT",
        },
    )
    not_modified = _Response(
        304,
        headers={"Cache-Control": "public, max-age=60"},
    )
    with patch(
        "core.chess_com.requests.get",
        side_effect=[first, not_modified],
    ) as request:
        assert get_current_rapid_rating("alice") == 1420
        assert get_current_rapid_rating("alice") == 1420

    assert request.call_count == 2
    conditional_headers = request.call_args_list[1].kwargs["headers"]
    assert conditional_headers["If-None-Match"] == 'W/"rapid-v1"'
    assert conditional_headers["If-Modified-Since"] == (
        "Sat, 26 Dec 2026 10:00:00 GMT"
    )
    cached = db.get_chess_com_api_cache(url)
    assert cached["payload"]["chess_rapid"]["last"]["rating"] == 1420
    assert cached["max_age"] == 60


def test_pubapi_fresh_cache_skips_requests_and_429_parses_retry_after(
    temporary_database,
    monkeypatch,
):
    response = _Response(
        200,
        {"archives": ["recent"]},
        {"Cache-Control": "public, max-age=300"},
    )
    with patch("core.chess_com.requests.get", return_value=response) as request:
        assert _get_json("https://api.chess.com/pub/player/alice/games/archives") == {
            "archives": ["recent"],
        }
        assert _get_json("https://api.chess.com/pub/player/alice/games/archives") == {
            "archives": ["recent"],
        }
    request.assert_called_once()

    limited = _Response(429, headers={"Retry-After": "120"})
    with patch("core.chess_com.requests.get", return_value=limited):
        with pytest.raises(ChessComRateLimitError) as error:
            _get_json("https://api.chess.com/pub/player/bob/stats")
    assert error.value.retry_after_seconds == 120


def test_rapid_ratings_are_account_specific_and_failures_keep_cached_rating(
    temporary_database,
    monkeypatch,
):
    db.save_chess_com_rapid_rating("Alice", 1450)
    db.save_chess_com_rapid_rating("Bob", 1710)
    monkeypatch.setattr(
        chess_com_sync,
        "get_current_rapid_rating",
        lambda _username: (_ for _ in ()).throw(requests.ConnectionError("offline")),
    )

    result = chess_com_sync._sync_one("Alice", "rapid")

    assert result["status"] == "error"
    assert db.get_chess_com_rapid_rating("alice")["rating"] == 1450
    assert db.get_chess_com_rapid_rating("bob")["rating"] == 1710
    state = db.get_chess_com_sync_state("Alice", "rapid")
    assert state["status"] == "error"
    assert state["last_error"] == "offline"
    assert state["next_sync_at"]


def test_rate_limit_failure_applies_retry_after_without_replacing_rating(
    temporary_database,
    monkeypatch,
):
    db.save_chess_com_rapid_rating("Alice", 1450)
    monkeypatch.setattr(
        chess_com_sync,
        "get_current_rapid_rating",
        lambda _username: (_ for _ in ()).throw(ChessComRateLimitError(3600)),
    )

    before = datetime.now(timezone.utc)
    result = chess_com_sync._sync_one("Alice", "rapid")
    retry_at = datetime.fromisoformat(
        db.get_chess_com_sync_state("Alice", "rapid")["next_sync_at"]
    )

    assert result["status"] == "error"
    assert timedelta(seconds=3590) <= retry_at - before <= timedelta(seconds=3610)
    assert db.get_chess_com_rapid_rating("Alice")["rating"] == 1450


def test_automatic_game_sync_preserves_cached_games_and_saves_new_records(
    temporary_database,
    monkeypatch,
):
    old_game = {
        "game_id": "old-game",
        "white": "Alice",
        "black": "Old Opponent",
        "result": "1-0",
        "date": "2026.01.01",
    }
    new_game = {
        "game_id": "new-game",
        "white": "Alice",
        "black": "New Opponent",
        "result": "0-1",
        "date": "2026.12.27",
    }
    db.save_games([old_game], "Alice")

    def sync_games(username):
        assert username == "Alice"
        return db.save_games([new_game], username)

    monkeypatch.setattr(chess_com_sync, "sync_recent_games", sync_games)
    result = chess_com_sync._sync_one("Alice", "games")

    assert result["status"] == "success"
    assert db.get_game_count(username="Alice") == 2
    assert db.get_chess_com_sync_state("Alice", "games")["status"] == "success"


def test_due_checks_respect_persistent_interval_and_retry_state(
    temporary_database,
    monkeypatch,
):
    now = datetime.now(timezone.utc)
    monkeypatch.setenv("CHESS_COM_RAPID_REFRESH_SECONDS", "7200")
    assert not chess_com_sync._is_due(
        {
            "status": "success",
            "last_successful_sync_at": now.isoformat(),
            "next_sync_at": (now + timedelta(hours=1)).isoformat(),
        },
        "rapid",
        now,
    )
    assert chess_com_sync._is_due(
        {
            "status": "error",
            "last_successful_sync_at": now.isoformat(),
            "next_sync_at": (now - timedelta(seconds=1)).isoformat(),
        },
        "rapid",
        now,
    )
    assert chess_com_sync._refresh_interval("rapid") == 7200


def test_startup_sync_is_non_overlapping_and_updates_persistent_state(
    temporary_database,
    monkeypatch,
):
    entered = threading.Event()
    release = threading.Event()

    def fetch_rating(username):
        assert username == "Alice"
        entered.set()
        assert release.wait(timeout=3)
        return 1510

    monkeypatch.setattr(chess_com_sync, "get_current_rapid_rating", fetch_rating)
    assert chess_com_sync.request_account_sync(
        "Alice",
        sync_types=("rapid",),
    )
    assert entered.wait(timeout=3)
    assert not chess_com_sync.request_account_sync(
        "alice",
        sync_types=("rapid",),
        force=True,
    )
    release.set()

    completed = None
    for _ in range(100):
        completed = chess_com_sync.consume_completed_sync("Alice")
        if completed is not None:
            break
        threading.Event().wait(.01)

    assert completed == [{"sync_type": "rapid", "status": "success"}]
    assert db.get_chess_com_rapid_rating("Alice")["rating"] == 1510
    state = db.get_chess_com_sync_state("Alice", "rapid")
    assert state["status"] == "success"
    assert state["last_successful_sync_at"]
    assert not chess_com_sync.request_account_sync(
        "Alice",
        sync_types=("rapid",),
    )
