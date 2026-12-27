from pathlib import Path
from unittest.mock import patch

import pytest

from database import db


PGN = """[Event "Chapter One"]
[Site "https://lichess.org/SMOKE001/ChapterOne"]
[ChapterName "Central setup"]

1. e4 {Keep the center flexible.} e5 2. Nf3 Nc6 *

[Event "Chapter Two"]
[Site "https://lichess.org/SMOKE001/ChapterTwo"]
[ChapterName "Open game development"]

1. d4 d5 2. c4 e6 *
"""


def test_opening_cards_study_navigation_annotations_and_bookmarks(
    tmp_path,
    monkeypatch,
):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "smoke.sqlite")
    db.init_database()
    from core.opening_academy import (
        import_lichess_study,
        is_chapter_bookmarked,
        seed_starter_repertoire,
    )

    seed_starter_repertoire("SmokeUser")
    import_lichess_study(
        "SMOKE001",
        "Study Test Opening",
        PGN,
        source_url="https://lichess.org/study/SMOKE001",
        reviewed=True,
    )

    app = AppTest.from_file(
        str(Path(__file__).parent / "main.py"),
        default_timeout=30,
    )
    app.session_state["active_chess_com_username"] = "SmokeUser"
    app.run()
    assert not app.exception
    app.radio(key="sidebar_navigation").set_value("♜ Opening Academy").run()
    assert not app.exception
    starter_ids = [
        *(f"CMW0000{index}" for index in range(1, 6)),
        *(f"CMB0000{index}" for index in range(1, 6)),
    ]
    assert all(
        app.button(key=f"learn_opening:smokeuser:{study_id}")
        for study_id in starter_ids
    )

    app.button(key="learn_opening:smokeuser:SMOKE001").click().run()
    assert not app.exception
    assert any("Opening study" in item.value for item in app.markdown)
    app.slider(key="study_step:SMOKE001:ChapterOne:0").set_value(1).run()
    assert any("Keep the center flexible." in item.value for item in app.markdown)

    app.button(key="open_chapter:SMOKE001:ChapterTwo").click().run()
    assert not app.exception
    assert app.session_state["opening_chapter:SMOKE001"] == "ChapterTwo"
    app.button(key="bookmark_chapter:SMOKE001:ChapterTwo").click().run()
    assert is_chapter_bookmarked(
        "SmokeUser",
        "SMOKE001",
        "ChapterTwo",
    )


def test_study_import_dialog_previews_before_confirming(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "import-smoke.sqlite")
    db.init_database()
    from core.opening_academy import list_opening_studies

    app = AppTest.from_file(
        str(Path(__file__).parent / "main.py"),
        default_timeout=30,
    )
    app.session_state["active_chess_com_username"] = "ImportUser"
    app.run()
    app.radio(key="sidebar_navigation").set_value("♜ Opening Academy").run()
    app.button(key="open_own_study_import").click().run()

    class Response:
        text = PGN

        def raise_for_status(self):
            return None

    with patch(
        "core.opening_academy.requests.get",
        return_value=Response(),
    ) as request:
        next(
            item for item in app.text_input
            if item.label == "Lichess Study ID or URL"
        ).set_value("https://lichess.org/study/SMOKE002")
        next(
            item for item in app.text_input
            if item.label == "Opening name"
        ).set_value("Imported Test Opening")
        next(
            item for item in app.button
            if item.label == "Load import preview"
        ).click().run()
        assert request.call_count == 1
        assert any("Central setup" in item.value for item in app.markdown)
        assert any("1 documented variations" in item.value for item in app.markdown)
        assert not any(
            study["study_id"] == "SMOKE002"
            for study in list_opening_studies()
        )

        app.button(key="confirm_lichess_import").click().run()

    assert not app.exception
    assert any(
        study["study_id"] == "SMOKE002"
        for study in list_opening_studies()
    )
