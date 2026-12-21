from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from database import db
from core.game_import import import_recent_games, load_more_games


def _game(game_id, end_time, white, black):
    return {
        "game_id": game_id,
        "white": white,
        "black": black,
        "result": "1-0",
        "pgn": '[Event "Test"]\n[Result "1-0"]\n\n1. e4 1-0',
        "date": "2025.01.01",
        "end_time": end_time,
        "time_control": "600+0",
        "time_class": "rapid",
        "rated": True,
        "white_rating": 1200,
        "black_rating": 1250,
    }


def _page(games, archive_url, game_id, has_more):
    return {
        "games": games,
        "cursor": {
            "archive_url": archive_url,
            "game_id": game_id,
        },
        "has_more": has_more,
    }


def test_import_pagination_is_persistent_and_scoped_by_username():
    with TemporaryDirectory() as directory:
        data_directory = Path(directory)
        with (
            patch.object(db, "DATABASE_PATH", data_directory / "games.db"),
            patch.object(db, "DATA_DIR", data_directory),
        ):
            db.init_database()
            shared = _game("shared-url", 200, "Alice", "Bob")
            older_alice = _game("alice-old", 100, "Alice", "Opponent")
            pages = [
                _page([shared], "alice-month", "shared-url", True),
                _page([shared], "bob-month", "shared-url", True),
                _page(
                    [shared, older_alice],
                    "alice-old-month",
                    "alice-old",
                    False,
                ),
            ]

            with patch(
                "core.game_import.fetch_games_page",
                side_effect=pages,
            ) as fetch_page:
                alice_initial = import_recent_games("Alice")
                bob_initial = import_recent_games("Bob")
                alice_more = load_more_games("Alice")
                alice_revisit = import_recent_games("ALICE")
                alice_complete = load_more_games("Alice")

            assert alice_initial["imported"] == 1
            assert alice_initial["games_loaded"] == 1
            assert bob_initial["imported"] == 1
            assert bob_initial["games_loaded"] == 1
            assert alice_more["imported"] == 1
            assert alice_more["duplicates"] == 1
            assert alice_more["games_loaded"] == 2
            assert alice_revisit["status"] == "complete"
            assert alice_complete["status"] == "complete"
            assert fetch_page.call_count == 3
            assert [
                call.args[0] for call in fetch_page.call_args_list
            ] == ["Alice", "Bob", "Alice"]
            assert fetch_page.call_args_list[2].kwargs["cursor"] == {
                "archive_url": "alice-month",
                "game_id": "shared-url",
            }

            alice_progress = db.get_import_progress("Alice")
            bob_progress = db.get_import_progress("Bob")
            assert alice_progress["archive_url"] == "alice-old-month"
            assert alice_progress["game_id"] == "alice-old"
            assert alice_progress["has_more"] == 0
            assert bob_progress["archive_url"] == "bob-month"
            assert bob_progress["game_id"] == "shared-url"
            assert bob_progress["has_more"] == 1
            assert [
                game["chess_com_game_id"]
                for game in db.get_recent_games(username="Alice")
            ] == ["shared-url", "alice-old"]
            assert [
                game["chess_com_game_id"]
                for game in db.get_recent_games(username="Bob")
            ] == ["shared-url"]
