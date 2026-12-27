from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import pytest

from core import chess_com
from database import db
from ui.game_review import _game_selector
from ui.settings import show_settings


def _temporary_database(directory):
    root = Path(directory)
    return (
        patch.object(db, "DATABASE_PATH", root / "games.db"),
        patch.object(db, "DATA_DIR", root),
    )


@pytest.fixture(autouse=True)
def isolate_account_preference_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(
        chess_com,
        "ACCOUNT_SETTINGS_PATH",
        tmp_path / "account.json",
    )


def _game(game_id, username, pgn=None):
    return {
        "game_id": game_id,
        "white": username,
        "black": "Opponent",
        "result": "1-0",
        "pgn": pgn,
        "date": "2025.01.01",
        "end_time": 1735689600,
        "archive_url": "https://api.chess.com/pub/player/alice/games/2025/01",
        "time_control": "600+0",
        "time_class": "rapid",
        "rated": True,
        "white_rating": 1200,
        "black_rating": 1250,
    }


def test_remember_me_restores_account_after_new_session(tmp_path, monkeypatch):
    settings_path = tmp_path / "account.json"
    monkeypatch.setattr(chess_com, "ACCOUNT_SETTINGS_PATH", settings_path)
    session = {}

    chess_com.activate_account(session, "Alice", remember_me=True)

    restarted_session = {}
    assert chess_com.restore_active_account(restarted_session) == "Alice"
    assert restarted_session["remember_chess_com_account"] is True
    assert settings_path.read_text() == (
        '{"username": "Alice", "remember_me": true}'
    )


def test_unchecked_remember_me_does_not_persist_username(
    tmp_path,
    monkeypatch,
):
    settings_path = tmp_path / "account.json"
    monkeypatch.setattr(chess_com, "ACCOUNT_SETTINGS_PATH", settings_path)
    session = {}

    chess_com.activate_account(session, "Alice", remember_me=True)
    chess_com.activate_account(session, "Bob", remember_me=False)

    assert not settings_path.exists()
    restarted_session = {}
    assert chess_com.restore_active_account(restarted_session) == ""


def test_switching_accounts_clears_previous_workspace_state():
    session = {
        "active_chess_com_username": "Alice",
        "my_games_page": 4,
        "my_games_search": "Opponent",
        "review_game_id": 25,
        "review_game_select": "old selection",
        "analysed_game": 25,
        "analysed_game_username": "alice",
        "game_lessons": [{"classification": "Mistake"}],
        "analysis_rating": 1400,
        "reviewed_game_ids": {25},
        "reviewed_game_ids_by_username": {"alice": {25}},
        "game_import_notice": {"username": "alice", "message": "Loaded"},
    }

    chess_com.activate_account(session, "Bob")

    assert session["active_chess_com_username"] == "Bob"
    for key in chess_com.ACCOUNT_SESSION_KEYS:
        assert key not in session


def test_settings_save_imports_for_new_active_account(tmp_path, monkeypatch):
    settings_path = tmp_path / "account.json"
    monkeypatch.setattr(chess_com, "ACCOUNT_SETTINGS_PATH", settings_path)
    session = {
        "active_chess_com_username": "",
        "account_username_input": "Alice",
        "remember_chess_com_account": False,
    }
    fake_st = MagicMock()
    fake_st.session_state = session
    fake_st.text_input.return_value = "Alice"
    fake_st.button.return_value = True

    with (
        patch("ui.settings.st", fake_st),
        patch(
            "ui.settings.import_recent_games",
            return_value={"status": "complete"},
        ) as import_recent,
        patch("ui.settings.import_status_message", return_value="Loaded"),
    ):
        show_settings()

    assert session["active_chess_com_username"] == "Alice"
    import_recent.assert_called_once_with("Alice")
    fake_st.checkbox.assert_called_once_with(
        "Remember me on this device",
        key="remember_chess_com_account_input",
    )
    assert session["remember_chess_com_account"] is False
    fake_st.rerun.assert_called_once()


def test_settings_switch_persists_old_analysis_before_clearing_session(
    tmp_path,
    monkeypatch,
):
    settings_path = tmp_path / "account.json"
    monkeypatch.setattr(chess_com, "ACCOUNT_SETTINGS_PATH", settings_path)
    database_patches = _temporary_database(tmp_path)
    with database_patches[0], database_patches[1]:
        db.init_database()
        db.save_games([_game("alice-game", "Alice", "saved pgn")], "Alice")
        alice_game = db.get_recent_games(username="Alice")[0]
        lessons = [{"ply_index": 1, "classification": "Mistake"}]
        session = {
            "active_chess_com_username": "Alice",
            "editing_chess_com_account": True,
            "account_username_input": "Bob",
            "remember_chess_com_account": False,
            "analysed_game": alice_game["id"],
            "analysed_game_username": "alice",
            "game_lessons": lessons,
            "analysis_rating": 1350,
            "review_game_id": alice_game["id"],
        }
        fake_st = MagicMock()
        fake_st.session_state = session
        fake_st.text_input.return_value = "Bob"
        fake_st.button.return_value = True

        with (
            patch("ui.settings.st", fake_st),
            patch(
                "ui.settings.import_recent_games",
                return_value={"status": "complete"},
            ) as import_recent,
            patch("ui.settings.import_status_message", return_value="Loaded"),
        ):
            show_settings()

        assert session["active_chess_com_username"] == "Bob"
        assert "game_lessons" not in session
        assert "review_game_id" not in session
        import_recent.assert_called_once_with("Bob")
        saved = db.get_game_review("Alice", "alice-game")
        assert saved["lessons"] == lessons
        assert saved["rating"] == 1350
        assert db.get_game_pgn(alice_game["id"], "Alice") == "saved pgn"


def test_game_review_uses_active_account_and_does_not_ask_for_username():
    with TemporaryDirectory() as directory:
        with _temporary_database(directory)[0], _temporary_database(directory)[1]:
            db.init_database()
            db.save_games([_game("alice-game", "Alice")], "Alice")
            db.save_games([_game("bob-game", "Bob")], "Bob")
            db.save_import_progress(
                "Alice",
                archive_url="archive",
                game_id="alice-game",
                has_more=False,
                games_loaded=1,
            )
            fake_st = MagicMock()
            fake_st.session_state = {
                "active_chess_com_username": "Alice",
            }
            fake_st.button.return_value = False
            fake_st.selectbox.side_effect = (
                lambda label, options, **kwargs: options[0]
            )

            with (
                patch("ui.game_review.st", fake_st),
                patch("ui.game_review.import_recent_games") as import_recent,
            ):
                selected, username = _game_selector()

    assert username == "Alice"
    assert selected["username"] == "Alice"
    assert "pgn" not in selected.keys()
    fake_st.text_input.assert_not_called()
    import_recent.assert_not_called()


def test_game_review_can_select_games_from_loaded_older_pages():
    with TemporaryDirectory() as directory:
        database_patches = _temporary_database(directory)
        with database_patches[0], database_patches[1]:
            db.init_database()
            db.save_games(
                [
                    {
                        **_game(f"game-{index}", "Alice"),
                        "end_time": 1735689600 - index,
                    }
                    for index in range(101)
                ],
                "Alice",
            )
            db.save_import_progress(
                "Alice",
                archive_url="archive",
                game_id="game-100",
                has_more=False,
                games_loaded=101,
            )
            fake_st = MagicMock()
            fake_st.session_state = {
                "active_chess_com_username": "Alice",
            }
            fake_st.button.return_value = False
            fake_st.selectbox.side_effect = (
                lambda label, options, **kwargs: options[-1]
            )

            with patch("ui.game_review.st", fake_st):
                selected, username = _game_selector()

    assert username == "Alice"
    assert selected["chess_com_game_id"] == "game-100"
    assert fake_st.selectbox.call_args.args[1][-1].endswith("#101")


def test_account_summaries_and_saved_reviews_are_isolated_and_persistent():
    with TemporaryDirectory() as directory:
        database_patches = _temporary_database(directory)
        with database_patches[0], database_patches[1]:
            db.init_database()
            pgn = '[Event "Test"]\n[White "Alice"]\n\n1. e4 *'
            db.save_games([_game("shared-game", "Alice", pgn)], "Alice")
            db.save_games([_game("shared-game", "Alice", pgn)], "Bob")
            alice_game = db.get_recent_games(username="Alice")[0]
            bob_game = db.get_recent_games(username="Bob")[0]
            lessons = [
                {
                    "ply_index": 1,
                    "classification": "Inaccuracy",
                    "score_after": {"type": "cp", "value": 20},
                },
            ]
            db.save_game_review(
                "Alice",
                "shared-game",
                lessons,
                rating=1300,
            )
            session = {"active_chess_com_username": "Alice"}

            chess_com.activate_account(session, "Bob")
            assert db.get_game_review("Bob", "shared-game") is None
            assert db.get_recent_games(username="Bob")[0]["id"] == bob_game["id"]
            chess_com.activate_account(session, "Alice")
            restored = db.get_game_review("Alice", "shared-game")

            assert restored["lessons"] == lessons
            assert restored["rating"] == 1300
            assert db.get_game_pgn(alice_game["id"], "Alice") == pgn
            assert db.get_recent_games(username="Alice")[0]["id"] == alice_game["id"]
            assert db.get_reviewed_game_ids("Alice") == {alice_game["id"]}


def test_saving_pgn_does_not_replace_existing_pgn():
    with TemporaryDirectory() as directory:
        database_patches = _temporary_database(directory)
        with database_patches[0], database_patches[1]:
            db.init_database()
            original_pgn = '[Event "Original"]\n\n1. e4 *'
            db.save_games([_game("game", "Alice", original_pgn)], "Alice")
            game = db.get_recent_games(username="Alice")[0]

            result = db.save_game_pgn(
                game["id"],
                "Alice",
                '[Event "Replacement"]\n\n1. d4 *',
            )

            assert result == original_pgn
            assert db.get_game_pgn(game["id"], "Alice") == original_pgn


def test_summary_pagination_calls_use_active_account():
    fake_st = MagicMock()
    fake_st.session_state = {"active_chess_com_username": "Alice"}
    fake_st.button.return_value = True

    with (
        patch("ui.game_review.st", fake_st),
        patch(
            "ui.game_review.get_import_progress",
            return_value={
                "archive_url": "archive",
                "game_id": "game",
                "has_more": True,
            },
        ),
        patch("ui.game_review.get_game_count", return_value=0),
        patch("ui.game_review.get_recent_games", return_value=[]),
        patch("ui.game_review.load_more_games") as load_more,
    ):
        selected, username = _game_selector()

    assert selected is None
    assert username == "Alice"
    load_more.assert_called_once_with("Alice")


def test_review_action_fetches_and_analyzes_only_selected_account_game():
    selected_game = {
        "id": 5,
        "chess_com_game_id": "alice-game",
        "username": "Alice",
        "white_player": "Alice",
        "black_player": "Opponent",
        "result": "1-0",
        "archive_url": "alice-archive",
        "time_control": "600+0",
        "played_at": "2025.01.01",
    }
    session = {"active_chess_com_username": "Alice"}
    fake_st = MagicMock()
    fake_st.session_state = session
    fake_st.columns.side_effect = lambda *args, **kwargs: [
        MagicMock(),
        MagicMock(),
    ]
    fake_st.button.return_value = True

    with (
        patch("ui.game_review.st", fake_st),
        patch("ui.game_review._panel_styles"),
        patch(
            "ui.game_review._game_selector",
            return_value=(selected_game, "Alice"),
        ),
        patch(
            "ui.game_review.get_game_review",
            return_value=None,
        ),
        patch(
            "ui.game_review.get_current_rapid_rating",
            return_value=1200,
        ) as get_rating,
        patch(
            "ui.game_review.get_game_pgn",
            side_effect=[None, '[Event "Test"]\n\n1. e4 *'],
        ),
        patch(
            "ui.game_review.fetch_game_pgn",
            return_value='[Event "Test"]\n\n1. e4 *',
        ) as fetch_pgn,
        patch(
            "ui.game_review.save_game_pgn",
            return_value='[Event "Test"]\n\n1. e4 *',
        ) as save_pgn,
        patch(
            "ui.game_review.analyze_game_for_review",
            return_value=[],
        ) as analyze,
        patch(
            "ui.game_review.build_review_packet",
            return_value={"explanation_requests": []},
        ),
        patch("ui.game_review.save_review_packet"),
        patch(
            "ui.game_review.build_game_lessons",
            return_value=[],
        ) as build_lessons,
        patch("ui.game_review.is_llm_enabled", return_value=False),
        patch("ui.game_review.save_game_review") as save_review,
        patch("ui.game_review._review_moves", return_value=[]),
        patch("ui.game_review._show_summary") as show_summary,
    ):
        from ui.game_review import show_game_review

        show_game_review()

    get_rating.assert_called_once_with("Alice")
    fetch_pgn.assert_called_once_with("alice-archive", "alice-game")
    save_pgn.assert_called_once_with(5, "Alice", '[Event "Test"]\n\n1. e4 *')
    analyze.assert_called_once()
    assert analyze.call_args.kwargs["player_color"] == "White"
    build_lessons.assert_called_once()
    save_review.assert_called_once_with(
        "Alice",
        "alice-game",
        [],
        rating=1200,
    )
    show_summary.assert_called_once()


def test_switching_back_restores_saved_analysis_for_game_review():
    with TemporaryDirectory() as directory:
        database_patches = _temporary_database(directory)
        with database_patches[0], database_patches[1]:
            db.init_database()
            db.save_games([_game("alice-game", "Alice", "saved pgn")], "Alice")
            selected_game = db.get_recent_games(
                username="Alice",
                include_pgn=False,
            )[0]
            lessons = [{"ply_index": 1, "classification": "Mistake"}]
            db.save_game_review("Alice", "alice-game", lessons, rating=1350)
            session = {"active_chess_com_username": "Alice"}
            fake_st = MagicMock()
            fake_st.session_state = session
            fake_st.columns.side_effect = lambda *args, **kwargs: [
                MagicMock(),
                MagicMock(),
            ]
            fake_st.button.return_value = False

            with (
                patch("ui.game_review.st", fake_st),
                patch("ui.game_review._panel_styles"),
                patch(
                    "ui.game_review._game_selector",
                    return_value=(selected_game, "Alice"),
                ),
                patch(
                    "ui.game_review._show_summary",
                ) as show_summary,
                patch("ui.game_review._review_moves", return_value=[]),
                patch(
                    "ui.game_review.analyze_game_for_review",
                ) as analyze,
            ):
                from ui.game_review import show_game_review

                show_game_review()

            assert session["game_lessons"] == lessons
            assert session["analysed_game"] == selected_game["id"]
            assert session["analysis_rating"] == 1350
            show_summary.assert_called_once()
            analyze.assert_not_called()


def test_legacy_games_migration_preserves_pgn_and_adds_archive_reference():
    with TemporaryDirectory() as directory:
        database_patches = _temporary_database(directory)
        with database_patches[0], database_patches[1]:
            path = db.DATABASE_PATH
            connection = db.sqlite3.connect(path)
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
            connection.execute("""
                CREATE TABLE game_reviews (
                    username TEXT NOT NULL COLLATE NOCASE,
                    chess_com_game_id TEXT NOT NULL,
                    lessons_json TEXT NOT NULL,
                    rating INTEGER,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (username, chess_com_game_id)
                )
            """)
            connection.execute("""
                INSERT INTO games (
                    chess_com_game_id, username, white_player, black_player,
                    result, pgn, played_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                "legacy-game",
                "Alice",
                "Alice",
                "Opponent",
                "1-0",
                "saved pgn",
                "2025.01.01",
            ))
            connection.execute("""
                INSERT INTO game_reviews (
                    username, chess_com_game_id, lessons_json, rating
                ) VALUES (?, ?, ?, ?)
            """, (
                "Alice",
                "legacy-game",
                '[{"classification": "Mistake"}]',
                1200,
            ))
            connection.commit()
            connection.close()

            db.init_database()

            game = db.get_recent_games(username="Alice")[0]
            assert game["pgn"] == "saved pgn"
            assert game["archive_url"] is None
            assert db.get_game_review("Alice", "legacy-game")["lessons"] == [
                {"classification": "Mistake"}
            ]
            with db.get_connection() as migrated:
                columns = {
                    row["name"]
                    for row in migrated.execute(
                        "PRAGMA table_info(games)"
                    ).fetchall()
                }
            assert "archive_url" in columns
