from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess
import pytest

from core.opening_academy import (
    build_variation_tree,
    create_opening_curriculum,
    fetch_lichess_study,
    get_curriculum_variation_groups,
    get_documented_move_options,
    get_opening_chapters,
    get_opening_mastery,
    get_starter_content,
    import_lichess_study,
    is_theory_complete,
    is_variation_unlocked,
    list_opening_studies,
    list_starter_openings,
    list_variation_lines,
    mark_theory_complete,
    record_opening_attempt,
    seed_starter_repertoire,
    set_study_reviewed,
    set_starter_opening_enabled,
    validate_documented_move,
)
from database import db


STUDY_ID = "AbCd1234"
PGN = """[Event "London System"]
[Site "https://lichess.org/AbCd1234/QwEr5678"]
[Annotator "Example Coach"]
[ChapterName "Mainline"]
[Opening "London System"]
[ECO "D02"]

1. d4 {A source-authored comment.} d5 (1... Nf6 {Documented alternative.}) 2. Bf4 *
"""


def _init_test_db(monkeypatch, directory):
    data_directory = Path(directory)
    monkeypatch.setattr(db, "DATABASE_PATH", data_directory / "test.db")
    monkeypatch.setattr(db, "DATA_DIR", data_directory)
    db.init_database()


def test_study_import_preserves_attribution_annotations_and_variations(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    study_id, chapters = import_lichess_study(
        STUDY_ID,
        "London System",
        PGN,
        study_name="London repertoire",
        source_url=f"https://lichess.org/study/{STUDY_ID}",
        license_info="No license stated",
    )
    assert study_id == STUDY_ID
    assert chapters == 1

    study = list_opening_studies()[0]
    chapter = get_opening_chapters(STUDY_ID)[0]
    assert study["author"] == "Example Coach"
    assert study["source_url"] == f"https://lichess.org/study/{STUDY_ID}"
    assert study["permission_status"] == "personal_only"
    assert study["license_info"] == "No license stated"
    assert study["source_version"].startswith("sha256:")
    assert study["imported_at"]
    assert study["reviewed"] == 0
    assert chapter["chapter_name"] == "Mainline"
    assert chapter["eco"] == "D02"
    assert "A source-authored comment." in chapter["pgn"]
    tree = build_variation_tree(chapter["pgn"])
    assert tree["children"][0]["comment"] == (
        "A source-authored comment."
    )
    lines = list_variation_lines(chapter["pgn"])
    assert len(lines) == 2
    alternatives = get_documented_move_options(chapter["pgn"], [0])
    assert {move["san"] for move in alternatives} == {"d5", "Nf6"}
    assert validate_documented_move(chapter["pgn"], [0], "d7d5")["correct"]
    assert validate_documented_move(chapter["pgn"], [0], "g8f6")["correct"]
    assert not validate_documented_move(chapter["pgn"], [0], "d7d6")["correct"]
    assert not any(
        "generated" in node["comment"].casefold()
        for node in tree["children"]
    )
    set_study_reviewed(STUDY_ID, True)
    import_lichess_study(STUDY_ID, "London System", PGN)
    assert list_opening_studies()[0]["reviewed"] == 1
    import_lichess_study(
        STUDY_ID,
        "London System",
        PGN.replace("2. Bf4 *", "2. Bf4 c5 *"),
    )
    refreshed = list_opening_studies()[0]
    assert refreshed["reviewed"] == 0
    assert refreshed["license_info"] is None


def test_study_import_rejects_illegal_variations_and_unsourced_redistribution(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        import_lichess_study(
            STUDY_ID,
            "London System",
            PGN.replace("1... Nf6", "1... Qa5"),
        )
    with pytest.raises(ValueError, match="permission"):
        import_lichess_study(
            STUDY_ID,
            "London System",
            PGN,
            permission_status="redistribution_permitted",
        )


def test_study_export_requests_annotations_and_can_export_one_chapter(monkeypatch):
    seen = {}

    class Response:
        text = PGN
        status_code = 200

        def raise_for_status(self):
            return None

    def fake_get(url, *, params, headers, timeout):
        seen.update(url=url, params=params, headers=headers, timeout=timeout)
        return Response()

    monkeypatch.setattr("core.opening_academy.requests.get", fake_get)
    pgn, source_url = fetch_lichess_study(
        f"https://lichess.org/study/{STUDY_ID}/QwEr5678"
    )
    assert pgn == PGN
    assert seen["url"].endswith(f"/{STUDY_ID}/QwEr5678.pgn")
    assert seen["params"] == {"comments": "true", "variations": "true"}
    assert seen["headers"]["User-Agent"] == "ChessMentor/1.0"
    assert seen["timeout"] == 30
    assert source_url.endswith(f"/{STUDY_ID}/QwEr5678")


def test_opening_attempts_require_delayed_recall_sessions_and_unlocking(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    _, _ = import_lichess_study(STUDY_ID, "London", PGN)
    chapter = get_opening_chapters(STUDY_ID)[0]
    lines = list_variation_lines(chapter["pgn"])
    first_key = lines[0]["variation_key"]
    assert not is_theory_complete(
        "Alice", STUDY_ID, chapter["chapter_id"], first_key
    )
    mark_theory_complete("Alice", STUDY_ID, chapter["chapter_id"], first_key)
    assert is_theory_complete(
        "Alice", STUDY_ID, chapter["chapter_id"], first_key
    )
    assert is_variation_unlocked("Alice", STUDY_ID, chapter["chapter_id"], lines, 0)
    assert not is_variation_unlocked("Alice", STUDY_ID, chapter["chapter_id"], lines, 1)

    for index in range(20):
        record_opening_attempt(
            "Alice",
            f"session-{index % 3}",
            STUDY_ID,
            chapter["chapter_id"],
            first_key,
            0,
            "d2d4",
            "d2d4",
            800,
        )
    with db.get_connection() as connection:
        first_attempt = connection.execute(
            "SELECT MIN(id) AS id FROM opening_attempts"
        ).fetchone()["id"]
        connection.execute(
            "UPDATE opening_attempts SET attempted_at = ? WHERE id = ?",
            (
                (datetime.now(timezone.utc) - timedelta(hours=25)).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
                first_attempt,
            ),
        )

    mastery = get_opening_mastery(
        "Alice", STUDY_ID, chapter["chapter_id"], first_key
    )
    assert mastery["status"] == "Mastered"
    assert mastery["attempts"] == 20
    assert mastery["sessions"] == 3
    assert mastery["delayed_recall"]
    assert mastery["unresolved_critical_mistakes"] == 0
    assert is_variation_unlocked("Alice", STUDY_ID, chapter["chapter_id"], lines, 1)

    record_opening_attempt(
        "Alice",
        "session-4",
        STUDY_ID,
        chapter["chapter_id"],
        first_key,
        0,
        "d2d4",
        "d2d5",
        1400,
    )
    after_mistake = get_opening_mastery(
        "Alice", STUDY_ID, chapter["chapter_id"], first_key
    )
    assert not after_mistake["mastered"]
    assert after_mistake["unresolved_critical_mistakes"] == 1
    assert not is_variation_unlocked(
        "Alice", STUDY_ID, chapter["chapter_id"], lines, 1
    )

    db.init_database()
    assert get_opening_mastery(
        "Alice", STUDY_ID, chapter["chapter_id"], first_key
    )["unresolved_critical_mistakes"] == 1
    assert get_opening_mastery(
        "Bob", STUDY_ID, chapter["chapter_id"], first_key
    )["attempts"] == 0


def test_missing_source_comments_remain_empty(tmp_path, monkeypatch):
    _init_test_db(monkeypatch, tmp_path)
    pgn = '[Event "Unannotated"]\n\n1. e4 e5 *'
    import_lichess_study(STUDY_ID, "Unannotated opening", pgn)
    tree = build_variation_tree(get_opening_chapters(STUDY_ID)[0]["pgn"])
    assert tree["children"][0]["comment"] == ""


def test_combined_curriculum_groups_identical_lines_without_dropping_conflicts(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    study_ids = [STUDY_ID, "EfGh5678", "IjKl9012"]
    import_lichess_study(study_ids[0], "London", PGN)
    import_lichess_study(study_ids[1], "London", PGN)
    import_lichess_study(
        study_ids[2],
        "London",
        PGN.replace("1... Nf6", "1... c5"),
    )
    with pytest.raises(ValueError, match="quality-reviewed"):
        create_opening_curriculum("London", study_ids)
    for study_id in study_ids:
        set_study_reviewed(study_id, True)

    curriculum_id = create_opening_curriculum("London", study_ids)
    groups = get_curriculum_variation_groups(curriculum_id)
    assert len(groups) == 3
    assert sorted(len(group["sources"]) for group in groups) == [1, 2, 3]
    assert {
        source["study_id"]
        for group in groups
        for source in group["sources"]
    } == set(study_ids)


def test_starter_repertoire_seeds_once_and_preserves_user_changes(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    assert seed_starter_repertoire("Alice") == 10
    assert len(list_starter_openings("Alice", side="white")) == 5
    assert len(list_starter_openings("Alice", side="black")) == 5
    assert seed_starter_repertoire("Alice") == 0

    italian = next(
        item for item in list_starter_openings("Alice", side="white")
        if item["opening_name"] == "Italian Game"
    )
    assert italian["explanation"]
    assert italian["plans"]
    assert get_starter_content(italian["study_id"])["side"] == "white"
    for starter in list_starter_openings("Alice", include_disabled=True):
        for position in starter["practice_positions"]:
            board = chess.Board(position["fen"])
            assert board.is_valid()
            assert board.turn == (
                chess.WHITE if starter["side"] == "white" else chess.BLACK
            )

    with db.get_connection() as connection:
        connection.execute(
            "UPDATE opening_studies SET opening_name = ? WHERE study_id = ?",
            ("My Italian notes", italian["study_id"]),
        )
        connection.execute(
            "UPDATE opening_chapters SET chapter_name = ? WHERE study_id = ?",
            ("My chapter name", italian["study_id"]),
        )
    seed_starter_repertoire("Alice")
    study = next(
        item for item in list_opening_studies()
        if item["study_id"] == italian["study_id"]
    )
    assert study["opening_name"] == "My Italian notes"
    assert get_opening_chapters(italian["study_id"])[0]["chapter_name"] == (
        "My chapter name"
    )


def test_starter_enablement_is_account_scoped_and_manual_studies_remain(
    tmp_path, monkeypatch
):
    _init_test_db(monkeypatch, tmp_path)
    seed_starter_repertoire("Alice")
    seed_starter_repertoire("Bob")
    italian_id = next(
        item["study_id"]
        for item in list_starter_openings("Alice", side="white")
        if item["opening_name"] == "Italian Game"
    )
    set_starter_opening_enabled("Alice", italian_id, False)
    assert len(list_starter_openings("Alice", side="white")) == 4
    assert len(list_starter_openings("Bob", side="white")) == 5
    assert len(list_starter_openings(
        "Alice", side="white", include_disabled=True
    )) == 5

    import_lichess_study(STUDY_ID, "London System", PGN)
    assert any(
        study["study_id"] == STUDY_ID
        for study in list_opening_studies()
    )
    db.init_database()
    assert len(list_starter_openings("Alice", side="black")) == 5
