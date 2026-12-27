import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from database import db
from ui.game_review import _game_player_color, _game_selector
from ui.my_games import _game_result, show_my_games, show_statistics


def _game(game_id, white, black):
    return {
        "game_id": game_id,
        "white": white,
        "black": black,
        "result": "1-0",
        "pgn": '[Event "Test"]\n[Result "1-0"]\n\n1. e4 e5 1-0',
        "date": "2025.01.01",
        "time_control": "600+0",
        "time_class": "rapid",
        "rated": True,
        "white_rating": 1200,
        "black_rating": 1250,
    }


def _temporary_database(directory):
    data_directory = Path(directory)
    database_path = data_directory / "chessmentor.db"
    patches = (
        patch.object(db, "DATABASE_PATH", database_path),
        patch.object(db, "DATA_DIR", data_directory),
    )
    return patches, database_path


def test_accounts_keep_separate_games_and_reimports_are_idempotent(
    monkeypatch,
):
    with TemporaryDirectory() as directory:
        patches, _ = _temporary_database(directory)
        with patches[0], patches[1]:
            db.init_database()
            shared_game = _game("shared-url", "Alice", "Bob")
            bob_only_game = _game("bob-url", "Bob", "Opponent")

            assert db.save_games([shared_game], "Alice") == (1, 0)
            assert db.save_games([shared_game, bob_only_game], "Bob") == (2, 0)
            assert db.save_games([shared_game], "ALICE") == (0, 1)

            alice_games = db.get_recent_games(username="alice")
            bob_games = db.get_recent_games(username="Bob")
            assert [game["chess_com_game_id"] for game in alice_games] == [
                "shared-url"
            ]
            assert {
                game["chess_com_game_id"] for game in bob_games
            } == {"shared-url", "bob-url"}
            assert db.get_game_count(username="Alice") == 1
            assert db.get_game_count(username="Bob") == 2
            assert db.get_recent_games(
                search="Opponent",
                username="Alice",
            ) == []

            shared_alice = alice_games[0]
            shared_bob = next(
                game
                for game in bob_games
                if game["chess_com_game_id"] == "shared-url"
            )
            assert _game_player_color(shared_alice, "Alice") == "White"
            assert _game_player_color(shared_bob, "Bob") == "Black"
            monkeypatch.setattr(
                "ui.my_games.get_active_username",
                lambda _session_state: "Alice",
            )
            assert _game_result(shared_alice) == ("Win", "win")
            monkeypatch.setattr(
                "ui.my_games.get_active_username",
                lambda _session_state: "Bob",
            )
            assert _game_result(shared_bob) == ("Loss", "loss")


def test_legacy_migration_preserves_known_owners_and_leaves_unknown_null():
    with TemporaryDirectory() as directory:
        patches, database_path = _temporary_database(directory)
        with patches[0], patches[1]:
            connection = sqlite3.connect(database_path)
            connection.execute("""
                CREATE TABLE games (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chess_com_game_id TEXT UNIQUE,
                    username TEXT,
                    white_player TEXT,
                    black_player TEXT,
                    result TEXT,
                    pgn TEXT,
                    played_at TEXT,
                    imported_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            connection.executemany(
                """
                INSERT INTO games (
                    chess_com_game_id, username, white_player, black_player,
                    result, pgn, played_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("known-url", "Alice", "Alice", "Opponent", "1-0", "pgn", "date"),
                    ("unknown-url", None, "Player", "Opponent", "0-1", "pgn", "date"),
                ],
            )
            connection.commit()
            connection.close()

            db.init_database()

            with db.get_connection() as migrated:
                owners = migrated.execute(
                    "SELECT chess_com_game_id, username FROM games ORDER BY id"
                ).fetchall()
            assert [(row["chess_com_game_id"], row["username"]) for row in owners] == [
                ("known-url", "Alice"),
                ("unknown-url", None),
            ]

            assert db.save_games([_game("known-url", "Alice", "Opponent")], "Bob") == (
                1,
                0,
            )
            assert db.get_game_count(username="Alice") == 1
            assert db.get_game_count(username="Bob") == 1
            assert db.get_recent_games(username="unknown-account") == []


def test_game_review_selector_loads_only_the_selected_account():
    with TemporaryDirectory() as directory:
        patches, _ = _temporary_database(directory)
        with patches[0], patches[1]:
            db.init_database()
            db.save_games(
                [_game("shared-url", "Alice", "Bob")],
                "Alice",
            )
            db.save_games(
                [_game("shared-url", "Alice", "Bob")],
                "Bob",
            )

            fake_st = MagicMock()
            fake_st.button.return_value = False
            with patch("ui.game_review.st", fake_st):
                for username in ("Alice", "Bob", "Alice"):
                    game = db.get_recent_games(username=username)[0]
                    db.save_import_progress(
                        username,
                        archive_url="archive",
                        game_id="game",
                        has_more=False,
                        games_loaded=1,
                    )
                    fake_st.session_state = {
                        "active_chess_com_username": username
                    }
                    fake_st.selectbox.side_effect = (
                        lambda label, options, **kwargs: options[0]
                    )

                    with patch(
                        "ui.game_review.import_recent_games"
                    ) as import_recent:
                        selected_game, selected_username = _game_selector()

                    assert selected_username == username
                    assert selected_game["username"] == username
                    assert "pgn" not in selected_game.keys()
                    import_recent.assert_not_called()
                    fake_st.text_input.assert_not_called()
                    assert (
                        selected_game["chess_com_game_id"]
                        == "shared-url"
                    )


def test_my_games_displays_only_the_selected_account():
    with TemporaryDirectory() as directory:
        patches, _ = _temporary_database(directory)
        with patches[0], patches[1]:
            db.init_database()
            db.save_games(
                [_game("alice-url", "Alice", "Opponent")],
                "Alice",
            )
            db.save_games(
                [_game("bob-url", "Bob", "Opponent")],
                "Bob",
            )

            fake_st = MagicMock()
            fake_st.text_input.return_value = ""
            fake_st.button.return_value = False
            fake_st.columns.return_value = (MagicMock(), MagicMock())
            with (
                patch("ui.my_games.st", fake_st),
                patch("ui.my_games.show_chess_com_sync_status"),
            ):
                for username in ("Alice", "Bob", "Alice"):
                    fake_st.session_state = {
                        "active_chess_com_username": username
                    }
                    with (
                        patch(
                            "ui.my_games._show_history",
                            wraps=_capture_games,
                        ) as show_history,
                        patch(
                            "ui.my_games._profile_panel",
                            wraps=_capture_profile,
                        ) as profile_panel,
                    ):
                        show_my_games()

                    expected_game = db.get_recent_games(
                        username=username
                    )[0]
                    show_history.assert_called_once()
                    shown_games = show_history.call_args.args[0]
                    assert len(shown_games) == 1
                    assert shown_games[0]["username"] == username
                    assert (
                        shown_games[0]["chess_com_game_id"]
                        == expected_game["chess_com_game_id"]
                    )
                    profile_panel.assert_called_once()
                    assert profile_panel.call_args.args[1] == username


def test_statistics_page_uses_selected_account_games():
    with TemporaryDirectory() as directory:
        patches, _ = _temporary_database(directory)
        with patches[0], patches[1]:
            db.init_database()
            db.save_games(
                [_game("alice-url", "Alice", "Opponent")],
                "Alice",
            )
            db.save_games(
                [_game("bob-url", "Bob", "Opponent")],
                "Bob",
            )
            fake_st = MagicMock()
            with patch("ui.my_games.st", fake_st):
                for username in ("Alice", "Bob", "Alice"):
                    fake_st.session_state = {
                        "active_chess_com_username": username
                    }
                    with patch(
                        "ui.my_games._show_statistics",
                        wraps=_capture_statistics,
                    ) as show_stats:
                        show_statistics()

                    show_stats.assert_called_once()
                    games, selected_username = show_stats.call_args.args
                    assert selected_username == username
                    assert len(games) == 1
                    assert games[0]["username"] == username


def _capture_games(games):
    return games


def _capture_profile(games, username):
    return games, username


def _capture_statistics(games, username):
    return games, username
