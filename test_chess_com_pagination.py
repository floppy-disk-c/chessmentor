from unittest.mock import patch

from core.chess_com import (
    fetch_games_page,
    fetch_latest_games,
    get_archives,
    parse_game,
)
from database import db


def _api_game(game_id, end_time, time_class="rapid"):
    return {
        "url": f"https://www.chess.com/game/live/{game_id}",
        "end_time": end_time,
        "time_class": time_class,
        "white": {"rating": 1200},
        "black": {"rating": 1250},
        "rated": True,
        "pgn": (
            '[Event "Test"]\n[White "Alice"]\n[Black "Bob"]\n'
            '[Date "2025.01.01"]\n[Result "*"]\n\n*'
        ),
    }


def _games(prefix, start, count, time_class="rapid"):
    return [
        _api_game(f"{prefix}-{index}", start + index, time_class)
        for index in range(count)
    ]


def test_initial_page_stops_at_100_newest_without_fetching_old_archives():
    archives = ["oldest", "middle", "latest"]
    latest = _games("latest", 1000, 140)
    with (
        patch("core.chess_com.get_archives", return_value=archives),
        patch(
            "core.chess_com.fetch_monthly_games",
            return_value=latest,
        ) as fetch_month,
    ):
        page = fetch_games_page("alice", limit=100)

    assert len(page["games"]) == 100
    assert [game["game_id"] for game in page["games"]] == [
        f"https://www.chess.com/game/live/latest-{index}"
        for index in range(139, 39, -1)
    ]
    assert fetch_month.call_args_list == [(( "latest",),)]
    assert page["cursor"] == {
        "archive_url": "latest",
        "game_id": "https://www.chess.com/game/live/latest-40",
    }
    assert page["has_more"] is True


def test_pagination_resumes_after_cursor_across_months_in_newest_first_order():
    archives = ["oldest", "middle", "latest"]
    archive_games = {
        "latest": _games("latest", 2000, 60),
        "middle": _games("middle", 1000, 80),
        "oldest": _games("oldest", 0, 70),
    }

    with (
        patch("core.chess_com.get_archives", return_value=archives),
        patch(
            "core.chess_com.fetch_monthly_games",
            side_effect=lambda archive: archive_games[archive],
        ) as fetch_month,
    ):
        first_page = fetch_games_page("alice", limit=100)
        second_page = fetch_games_page(
            "alice",
            cursor=first_page["cursor"],
            limit=100,
        )
        third_page = fetch_games_page(
            "alice",
            cursor=second_page["cursor"],
            limit=100,
        )

    assert len(first_page["games"]) == 100
    assert [game["end_time"] for game in first_page["games"]] == sorted(
        (game["end_time"] for game in first_page["games"]),
        reverse=True,
    )
    assert first_page["games"][-1]["game_id"].endswith("middle-40")

    assert len(second_page["games"]) == 100
    assert [game["end_time"] for game in second_page["games"]] == sorted(
        (game["end_time"] for game in second_page["games"]),
        reverse=True,
    )
    assert second_page["games"][0]["game_id"].endswith("middle-39")
    assert second_page["games"][-1]["game_id"].endswith("oldest-10")
    assert second_page["has_more"] is True

    assert len(third_page["games"]) == 10
    assert third_page["games"][0]["game_id"].endswith("oldest-9")
    assert third_page["games"][-1]["game_id"].endswith("oldest-0")
    assert third_page["has_more"] is False
    assert [
        call.args[0] for call in fetch_month.call_args_list
    ] == [
        "latest",
        "middle",
        "middle",
        "oldest",
        "oldest",
    ]


def test_fewer_than_100_games_fetches_all_archives():
    archives = ["oldest", "latest"]
    archive_games = {
        "oldest": _games("old", 0, 20),
        "latest": _games("new", 100, 30),
    }
    with (
        patch("core.chess_com.get_archives", return_value=archives),
        patch(
            "core.chess_com.fetch_monthly_games",
            side_effect=lambda archive: archive_games[archive],
        ) as fetch_month,
    ):
        page = fetch_games_page("alice", limit=100)

    assert len(page["games"]) == 50
    assert page["has_more"] is False
    assert [call.args[0] for call in fetch_month.call_args_list] == [
        "latest",
        "oldest",
    ]
    assert [game["end_time"] for game in page["games"]] == sorted(
        (game["end_time"] for game in page["games"]),
        reverse=True,
    )


def test_exactly_100_games_at_oldest_archive_disables_more_pages():
    with (
        patch("core.chess_com.get_archives", return_value=["only"]),
        patch(
            "core.chess_com.fetch_monthly_games",
            return_value=_games("only", 0, 100),
        ),
    ):
        page = fetch_games_page("alice", limit=100)

    assert len(page["games"]) == 100
    assert page["has_more"] is False


def test_listing_summary_ignores_pgn_and_uses_archive_metadata():
    game = _api_game("selected", 1735689600)
    game["white"].update({"username": "Alice", "result": "win"})
    game["black"].update({"username": "Bob", "result": "resigned"})
    game["time_control"] = "600+0"
    game["pgn"] = "not valid PGN and must not be parsed"

    with (
        patch("core.chess_com.get_archives", return_value=["january"]),
        patch("core.chess_com.fetch_monthly_games", return_value=[game]),
    ):
        page = fetch_games_page("alice", time_class=None)

    assert page["games"] == [
        {
            "game_id": game["url"],
            "white": "Alice",
            "black": "Bob",
            "result": "1-0",
            "pgn": None,
            "date": "2025.01.01",
            "end_time": 1735689600,
            "archive_url": "january",
            "time_control": "600+0",
            "time_class": "rapid",
            "rated": True,
            "white_rating": 1200,
            "black_rating": 1250,
        },
    ]


def test_summary_recognizes_draw_termination_for_either_player():
    game = _api_game("draw", 1735689600)
    game["white"]["result"] = "resigned"
    game["black"]["result"] = "stalemate"
    del game["rated"]

    summary = parse_game(game)

    assert summary["result"] == "1/2-1/2"
    assert summary["rated"] is None


def test_api_response_cache_is_account_scoped_and_returns_independent_values(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "cache.sqlite")
    db.init_database()
    response = type(
        "Response",
        (),
        {
            "status_code": 200,
            "headers": {"Cache-Control": "public, max-age=60"},
            "raise_for_status": lambda self: None,
            "json": lambda self: {"archives": ["alice-archive"]},
        },
    )()
    with patch("core.chess_com.requests.get", return_value=response) as request:
        alice_archives = get_archives("alice")
        alice_archives.clear()
        assert get_archives("alice") == ["alice-archive"]
        assert get_archives("bob") == ["alice-archive"]

    assert request.call_count == 2
    assert request.call_args_list[0].args[0].endswith("/alice/games/archives")
    assert request.call_args_list[1].args[0].endswith("/bob/games/archives")


def test_incremental_refresh_reads_only_the_two_latest_archives(monkeypatch):
    monkeypatch.setattr(
        "core.chess_com.get_archives",
        lambda username, *, use_cache: ["old", "previous", "latest"],
    )
    fetched = []

    def fetch_month(archive, *, use_cache):
        fetched.append((archive, use_cache))
        return _games(archive, 10, 2)

    monkeypatch.setattr("core.chess_com.fetch_monthly_games", fetch_month)
    games = fetch_latest_games("alice", force_refresh=True)

    assert [archive for archive, _ in fetched] == ["previous", "latest"]
    assert all(not use_cache for _, use_cache in fetched)
    assert {game["archive_url"] for game in games} == {"previous", "latest"}
