from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.lichess_api import LichessInvalidTokenError, LichessPermissionError
from database import db


def _settings_app(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "settings.sqlite")
    db.init_database()
    app = AppTest.from_file(str(Path(__file__).parent / "main.py"), default_timeout=30)
    app.session_state["active_chess_com_username"] = ""
    app.run()
    app.radio(key="sidebar_navigation").set_value("⚙ Settings").run()
    return app


def test_settings_validates_personal_token_without_exposing_it(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "settings.sqlite")
    db.init_database()
    monkeypatch.setenv("LICHESS_API_TOKEN", "server-only-token")
    monkeypatch.setattr(
        "ui.settings.validate_token",
        lambda token: {
            "username": "ConnectedPlayer",
            "puzzle_rating": 1800,
            "rating_deviation": 60,
        },
    )

    app = AppTest.from_file(str(Path(__file__).parent / "main.py"), default_timeout=30)
    app.session_state["active_chess_com_username"] = "SettingsUser"
    app.run()
    app.radio(key="sidebar_navigation").set_value("⚙ Settings").run()
    assert any("Token configured but not validated" in item.value for item in app.info)
    assert any("puzzle:read" in item.value for item in app.markdown)

    app.button(key="settings_validate_lichess").click().run()
    assert not app.exception
    assert any("Token configured and validated" in item.value for item in app.success)
    assert "server-only-token" not in repr(app)


def test_settings_reports_missing_lichess_token(tmp_path, monkeypatch):
    monkeypatch.setattr("ui.settings.configured_token", lambda *args: "")

    app = _settings_app(tmp_path, monkeypatch)

    assert any("Missing token" in item.value for item in app.error)


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (LichessInvalidTokenError, "Invalid token"),
        (LichessPermissionError, "Missing permissions"),
    ],
)
def test_settings_distinguishes_invalid_token_and_missing_scope(
    tmp_path, monkeypatch, exception, message
):
    monkeypatch.setattr("ui.settings.configured_token", lambda *args: "test-token")

    def reject_token(_token):
        raise exception("mocked Lichess rejection")

    monkeypatch.setattr("ui.settings.validate_token", reject_token)
    app = _settings_app(tmp_path, monkeypatch)
    app.button(key="settings_validate_lichess").click().run()

    assert any(message in item.value for item in app.error)
    assert "test-token" not in repr(app)
