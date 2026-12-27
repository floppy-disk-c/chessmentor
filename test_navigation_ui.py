from pathlib import Path

from streamlit.testing.v1 import AppTest

from database import db
from ui.navigation import PENDING_NAVIGATION_KEY


def test_dashboard_navigation_callback_changes_sidebar_without_radio_crash(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "navigation.sqlite")
    db.init_database()

    app = AppTest.from_file(str(Path(__file__).parent / "main.py"), default_timeout=30)
    app.session_state["active_chess_com_username"] = ""
    app.run()
    app.button(key="dashboard_settings").click().run()

    assert not app.exception
    assert app.radio(key="sidebar_navigation").value == "⚙ Settings"
    assert PENDING_NAVIGATION_KEY not in app.session_state
