from pathlib import Path

from streamlit.testing.v1 import AppTest

from core.opening_academy import (
    get_opening_chapters,
    get_opening_practice_session,
    import_lichess_study,
)
from database import db


PGN = """[Event "Practice UI"]
[ChapterName "Main line"]
[Site "https://lichess.org/UIPrAct1/Chapter1"]

1. e4 {Central control.} e5 (1... c5 {Alternative response.}) 2. Nf3 Nc6 *
"""


def test_study_workspace_starts_persistent_practice_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "practice-ui.sqlite")
    db.init_database()
    import_lichess_study("UIPrAct1", "Practice UI Opening", PGN)

    app = AppTest.from_file(str(Path(__file__).parent / "main.py"), default_timeout=30)
    app.session_state["active_chess_com_username"] = "PracticeUser"
    app.run()
    app.radio(key="sidebar_navigation").set_value("♜ Opening Academy").run()
    app.button(key="learn_opening:practiceuser:UIPrAct1").click().run()
    app.radio(
        key="learning_mode:UIPrAct1:Chapter1"
    ).set_value("Play against my repertoire").run()
    assert not app.exception

    app.button(key="start_repertoire:repertoire_practice:practiceuser:UIPrAct1:Chapter1").click().run()
    assert not app.exception
    state = app.session_state[
        "repertoire_practice:practiceuser:UIPrAct1:Chapter1"
    ]
    assert state["side"] == "white"
    assert state["mode"] == "guided"
    assert state["path"] == []
    persisted = get_opening_practice_session(
        "PracticeUser",
        "UIPrAct1",
        get_opening_chapters("UIPrAct1")[0]["chapter_id"],
    )
    assert persisted["side"] == "white"
    assert persisted["mode"] == "guided"
