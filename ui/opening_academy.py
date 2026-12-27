import time
import uuid

import chess
import chess.svg
import streamlit as st
import streamlit.components.v1 as components

from core.chess_com import get_active_username
from core.opening_academy import (
    create_opening_curriculum,
    fetch_lichess_study,
    get_curriculum_studies,
    get_curriculum_variation_groups,
    get_documented_move_options,
    get_mastery_settings,
    get_opening_chapters,
    get_opening_mastery,
    import_lichess_study,
    is_theory_complete,
    is_variation_unlocked,
    list_opening_curricula,
    list_opening_studies,
    list_variation_lines,
    mark_theory_complete,
    record_opening_attempt,
    save_mastery_settings,
    set_study_reviewed,
    validate_documented_move,
)


def _scope():
    return get_active_username(st.session_state) or "__local__"


def _session_id(username):
    key = f"opening_session_id:{username.casefold()}"
    if key not in st.session_state:
        st.session_state[key] = str(uuid.uuid4())
    return st.session_state[key]


def _board(board):
    components.html(
        chess.svg.board(
            board=board,
            size=480,
            coordinates=True,
            colors={
                "square light": "#d8b98b",
                "square dark": "#805b3b",
                "margin": "#262421",
            },
        ),
        height=500,
        scrolling=False,
    )


def _line_label(line):
    board = chess.Board(line["start_fen"])
    san = []
    for uci in line["moves"]:
        move = chess.Move.from_uci(uci)
        san.append(board.san(move))
        board.push(move)
    return " ".join(san)


def _import_study_panel():
    st.subheader("Import a selected Lichess Study")
    st.caption(
        "Imports are user-initiated and stored locally for personal study by "
        "default. Public availability is not redistribution permission."
    )
    with st.form("lichess_study_import_form"):
        study_id = st.text_input("Lichess Study ID or URL")
        opening_name = st.text_input("Opening name")
        study_name = st.text_input("Study name (optional)")
        author = st.text_input("Creator / author (optional)")
        pgn_file = st.file_uploader(
            "Or select a previously exported study PGN",
            type=["pgn"],
            key="opening_pgn_upload",
        )
        permission = st.selectbox(
            "Content permission",
            [
                "Personal local use only (default)",
                "I have explicit redistribution permission",
            ],
        )
        license_info = st.text_input(
            "License or permission basis (required for redistribution)"
        )
        submitted = st.form_submit_button("Import study")
    if not submitted:
        return
    try:
        if pgn_file is not None:
            pgn_text = pgn_file.getvalue().decode("utf-8-sig")
            source_url = None
        else:
            pgn_text, source_url = fetch_lichess_study(study_id)
        status = (
            "redistribution_permitted"
            if permission.startswith("I have")
            else "personal_only"
        )
        imported_id, chapters = import_lichess_study(
            study_id,
            opening_name,
            pgn_text,
            study_name=study_name or None,
            author=author or None,
            source_url=source_url,
            license_info=license_info or None,
            permission_status=status,
        )
        st.success(
            f"Imported {chapters} chapter(s) from "
            f"[Lichess Study {imported_id}]"
            f"(https://lichess.org/study/{imported_id})."
        )
        st.info(
            "The study is not yet in your reviewed curriculum. Check its "
            "attribution, theory, annotations, and any stated permissions first."
        )
    except Exception as error:
        st.error(f"Could not import study: {error}")


def _mastery_settings_panel(username):
    settings = get_mastery_settings(username)
    with st.expander("Mastery and review criteria"):
        with st.form(f"opening_mastery_settings:{username.casefold()}"):
            attempts = st.number_input(
                "Minimum attempts",
                min_value=1,
                max_value=500,
                value=settings["min_attempts"],
            )
            window = st.number_input(
                "Accuracy window",
                min_value=1,
                max_value=500,
                value=settings["window_attempts"],
            )
            accuracy = st.slider(
                "Minimum window accuracy",
                min_value=0.5,
                max_value=1.0,
                value=float(settings["min_accuracy"]),
                step=0.01,
            )
            sessions = st.number_input(
                "Separate successful sessions",
                min_value=1,
                max_value=100,
                value=settings["min_sessions"],
            )
            delay = st.number_input(
                "Delayed recall interval (hours)",
                min_value=0,
                max_value=8760,
                value=settings["delayed_recall_hours"],
            )
            if st.form_submit_button("Save criteria"):
                try:
                    save_mastery_settings(
                        username,
                        min_attempts=int(attempts),
                        window_attempts=int(window),
                        min_accuracy=accuracy,
                        min_sessions=int(sessions),
                        delayed_recall_hours=int(delay),
                    )
                    st.success("Mastery criteria saved.")
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))


def _theory_view(username, study, chapter, lines):
    if not lines:
        st.info("This chapter has no moves to study.")
        return
    labels = [_line_label(line) for line in lines]
    selection = st.selectbox(
        "Source variation",
        range(len(lines)),
        format_func=lambda index: f"Variation {index + 1}: {labels[index]}",
        key=f"theory_line:{chapter['study_id']}:{chapter['chapter_id']}",
    )
    line = lines[selection]
    step = st.slider(
        "Move navigation",
        min_value=0,
        max_value=len(line["moves"]),
        value=0,
        key=f"theory_step:{chapter['study_id']}:{chapter['chapter_id']}:{selection}",
    )
    variation_key = line["variation_key"]
    theory_complete = is_theory_complete(
        username, study["study_id"], chapter["chapter_id"], variation_key
    )
    board = chess.Board(line["start_fen"])
    comments = []
    for ply, branch_index in enumerate(line["path"][:step]):
        choices = get_documented_move_options(
            chapter["pgn"], line["path"][:ply]
        )
        selected = choices[branch_index]
        board.push_uci(selected["uci"])
        if selected["comment"]:
            comments.append(f"**{selected['san']}** — {selected['comment']}")
    first, second = st.columns([1, 1])
    with first:
        _board(board)
    with second:
        st.markdown("#### Source annotations")
        if comments:
            for comment in comments:
                st.markdown(comment)
        else:
            st.info("The selected source line has no annotations at this point.")
        st.caption(
            "Moves and comments are from the imported study; no missing "
            "theory or annotations are generated."
        )
        st.markdown(f"**Chapter:** {chapter['chapter_name']}")
        if chapter.get("eco"):
            st.markdown(f"**ECO:** {chapter['eco']}")
        if theory_complete:
            st.success("Theory completion saved.")
        elif step == len(line["moves"]) and st.button(
            "Mark this variation's theory complete",
            key=f"complete_theory:{study['study_id']}:{chapter['chapter_id']}:{variation_key}",
        ):
            mark_theory_complete(
                username,
                study["study_id"],
                chapter["chapter_id"],
                variation_key,
            )
            st.rerun()


def _practice_view(username, study, chapter, lines, line_index):
    line = lines[line_index]
    variation_key = line["variation_key"]
    mastery = get_opening_mastery(
        username, study["study_id"], chapter["chapter_id"], variation_key
    )
    if not is_theory_complete(
        username, study["study_id"], chapter["chapter_id"], variation_key
    ):
        st.warning(
            "Locked: complete the theory navigation for this variation before practice."
        )
        return
    if not is_variation_unlocked(
        username, study["study_id"], chapter["chapter_id"], lines, line_index
    ):
        previous = lines[line_index - 1]
        criteria = get_mastery_settings(username)
        previous_mastery = get_opening_mastery(
            username,
            study["study_id"],
            chapter["chapter_id"],
            previous["variation_key"],
        )
        st.warning(
            "Locked: master the previous documented branch before unlocking this one "
            f"(current status: {previous_mastery['status']}). Requires at least "
            f"{criteria['min_attempts']} attempts, {criteria['min_accuracy']:.0%} "
            f"accuracy over the latest {criteria['window_attempts']}, "
            f"{criteria['min_sessions']} separate successful sessions, delayed "
            f"recall after {criteria['delayed_recall_hours']} hours, and no "
            "unresolved mistakes."
        )
        return

    state_key = (
        f"opening_practice:{username.casefold()}:{study['study_id']}:"
        f"{chapter['chapter_id']}:{variation_key}"
    )
    state = st.session_state.get(state_key)
    restart = st.button(
        "Restart this variation",
        key=f"restart_opening:{state_key}",
    )
    if state is None or restart:
        state = {
            "board": chess.Board(line["start_fen"]),
            "path": [],
            "active_variation_key": variation_key,
            "started": time.monotonic(),
            "feedback": None,
            "reveal": False,
            "complete": False,
        }
        st.session_state[state_key] = state

    options = get_documented_move_options(chapter["pgn"], state["path"])
    if not options:
        state["complete"] = True
    active_key = state.get("active_variation_key", variation_key)
    mastery = get_opening_mastery(
        username, study["study_id"], chapter["chapter_id"], active_key
    )
    left, right = st.columns([1, 1])
    with left:
        _board(state["board"])
    with right:
        st.markdown("#### Recall the source moves")
        st.caption(
            "Annotations and next moves are hidden during practice. Only "
            "documented branches in this imported study are accepted."
        )
        if state["feedback"] is True:
            st.success("Correct — this move is documented in the selected study.")
        elif state["feedback"] is False:
            st.error("That move is not a documented move at this position.")
        if not state["complete"]:
            with st.form(f"opening_move_form:{state_key}"):
                move_text = st.text_input("Your move (SAN or UCI)")
                submitted = st.form_submit_button("Submit move")
            if submitted:
                try:
                    move = state["board"].parse_san(move_text.strip())
                except ValueError:
                    try:
                        move = chess.Move.from_uci(move_text.strip())
                    except ValueError:
                        move = None
                played = move.uci() if move else move_text.strip()
                move_validation = validate_documented_move(
                    chapter["pgn"], state["path"], played
                )
                matching = move_validation["move"]
                next_path = (
                    [*state["path"], matching["branch_index"]]
                    if matching
                    else None
                )
                routed_line = next(
                    (
                        candidate for candidate in lines
                        if next_path
                        and candidate["path"][:len(next_path)] == next_path
                    ),
                    None,
                )
                routed_index = next(
                    (
                        index for index, candidate in enumerate(lines)
                        if routed_line
                        and candidate["variation_key"]
                        == routed_line["variation_key"]
                    ),
                    None,
                )
                attempt_key = (
                    routed_line["variation_key"]
                    if matching and routed_line
                    else active_key
                )
                expected = "|".join(
                    item["uci"] for item in move_validation["alternatives"]
                )
                record_opening_attempt(
                    username,
                    _session_id(username),
                    study["study_id"],
                    chapter["chapter_id"],
                    attempt_key,
                    len(state["path"]),
                    expected,
                    played,
                    max(0, int((time.monotonic() - state["started"]) * 1000)),
                )
                state["feedback"] = bool(matching)
                state["started"] = time.monotonic()
                state["reveal"] = False
                if matching:
                    state["board"].push_uci(matching["uci"])
                    state["path"] = next_path
                    if routed_line:
                        state["active_variation_key"] = routed_line["variation_key"]
                    switched_line = (
                        routed_line
                        and routed_line["variation_key"] != variation_key
                    )
                    route_studied = (
                        routed_line
                        and is_theory_complete(
                            username,
                            study["study_id"],
                            chapter["chapter_id"],
                            routed_line["variation_key"],
                        )
                    )
                    route_unlocked = (
                        routed_index is not None
                        and is_variation_unlocked(
                            username,
                            study["study_id"],
                            chapter["chapter_id"],
                            lines,
                            routed_index,
                        )
                    )
                    if switched_line and (not route_studied or not route_unlocked):
                        state["complete"] = True
                        state["stopped_for_theory"] = not route_studied
                        state["stopped_for_unlock"] = (
                            route_studied and not route_unlocked
                        )
                    elif not get_documented_move_options(
                        chapter["pgn"], state["path"]
                    ):
                        state["complete"] = True
                st.rerun()
        if state["feedback"] is False:
            if st.button(
                "Show documented move(s)",
                key=f"reveal_opening:{state_key}",
            ):
                state["reveal"] = True
            if state["reveal"]:
                st.info("Documented alternatives: " + ", ".join(
                    item["san"] for item in options
                ))
        if state["complete"]:
            if state.get("stopped_for_theory"):
                st.info(
                    "Correct documented alternative. Complete that branch's "
                    "theory before continuing its practice."
                )
            elif state.get("stopped_for_unlock"):
                st.info(
                    "Correct documented alternative. It remains locked until "
                    "the prior variation is mastered."
                )
            else:
                st.success("End of this source variation reached. You can practise it again.")
        st.markdown("#### Long-term progress")
        st.write(
            f"Status: **{mastery['status']}** · "
            f"{mastery['correct']}/{mastery['attempts']} correct · "
            f"{mastery['accuracy']:.0%} latest-window accuracy · "
            f"{mastery['sessions']} separate successful sessions · "
            f"{mastery['unresolved_critical_mistakes']} unresolved mistakes"
        )
        st.caption(
            "Mastery requires the configured attempt count, accuracy window, "
            "separate sessions, delayed recall, and no unresolved mistakes."
        )
        if mastery["due_at"]:
            st.caption(f"Next spaced review: {mastery['due_at']}")


def _study_workspace(username, study):
    st.markdown(f"### {study['opening_name']} — {study['study_name']}")
    st.markdown(f"Source: [{study['source_url']}]({study['source_url']})")
    st.markdown(f"Creator: {study['author'] or 'Not identified in source'}")
    st.markdown(f"Import date: {study['imported_at']}")
    st.markdown(
        f"Permission: {study['permission_status']} · "
        f"{study['license_info'] or 'No license information recorded'}"
    )
    if not study["reviewed"]:
        st.warning(
            "Imported content has not been quality-reviewed and is not yet "
            "included in your personal curriculum. Popularity is not proof of accuracy."
        )
        preview_chapters = get_opening_chapters(study["study_id"])
        if preview_chapters:
            preview = st.selectbox(
                "Preview chapter before adding",
                preview_chapters,
                format_func=lambda item: item["chapter_name"],
                key=f"opening_preview_chapter:{study['study_id']}",
            )
            preview_lines = list_variation_lines(preview["pgn"])
            if preview_lines:
                _theory_view(username, study, preview, preview_lines)
        if st.button(
            "I reviewed this study; add it to my personal curriculum",
            key=f"review_study:{study['study_id']}",
        ):
            set_study_reviewed(study["study_id"], True)
            st.rerun()
        return

    chapters = get_opening_chapters(study["study_id"])
    if not chapters:
        st.info("No chapters are available for this study.")
        return
    chapter = st.selectbox(
        "Chapter",
        chapters,
        format_func=lambda item: item["chapter_name"],
        key=f"opening_chapter:{study['study_id']}",
    )
    lines = list_variation_lines(chapter["pgn"])
    if not lines:
        st.info("This source chapter contains no variation lines.")
        return
    _study_progress(username, study, chapter, lines)
    mode = st.radio(
        "Learning phase",
        ["Study theory", "Practise recall"],
        horizontal=True,
        key=f"learning_mode:{study['study_id']}:{chapter['chapter_id']}",
    )
    if mode == "Study theory":
        _theory_view(username, study, chapter, lines)
    else:
        line_index = st.selectbox(
            "Variation to practise",
            range(len(lines)),
            format_func=lambda index: (
                f"Variation {index + 1}: "
                f"{'Mainline' if all(branch == 0 for branch in lines[index]['path']) else 'Documented alternative'}"
            ),
            key=f"practice_line:{study['study_id']}:{chapter['chapter_id']}",
        )
        _practice_view(username, study, chapter, lines, line_index)


def _study_progress(username, study, chapter, lines):
    st.markdown("#### Variation progression")
    for index, line in enumerate(lines):
        mastery = get_opening_mastery(
            username,
            study["study_id"],
            chapter["chapter_id"],
            line["variation_key"],
        )
        unlocked = is_variation_unlocked(
            username,
            study["study_id"],
            chapter["chapter_id"],
            lines,
            index,
        )
        state = mastery["status"] if unlocked else "Locked"
        theory_complete = is_theory_complete(
            username,
            study["study_id"],
            chapter["chapter_id"],
            line["variation_key"],
        )
        practice_unlocked = unlocked and theory_complete
        due_text = (
            f"; review due {mastery['due_at']}"
            if mastery["due_at"]
            else ""
        )
        st.caption(
            f"{'🔓' if practice_unlocked else '🔒'} Variation {index + 1} "
            f"({'Mainline' if all(branch == 0 for branch in line['path']) else 'Documented alternative'})"
            f" — {'Theory complete' if theory_complete else 'Theory not completed'}; "
            f"{state}; {mastery['accuracy']:.0%} recent / "
            f"{mastery['overall_accuracy']:.0%} overall accuracy{due_text}"
        )


def show_opening_academy():
    st.title("Opening Academy")
    st.caption(
        "Study and practise only the moves and annotations in the Lichess "
        "Studies you choose to import. No built-in opening theory is fabricated."
    )
    username = _scope()
    _mastery_settings_panel(username)
    with st.expander("Import a study", expanded=not list_opening_studies()):
        _import_study_panel()

    studies = list_opening_studies()
    if not studies:
        st.info(
            "No opening content is bundled. Import a publicly accessible "
            "Lichess Study and review its source and permissions to begin."
        )
        return
    reviewed_studies = list_opening_studies(reviewed_only=True)
    if reviewed_studies:
        with st.expander("Combine reviewed study sources into a curriculum"):
            with st.form("create_opening_curriculum"):
                curriculum_name = st.text_input("Curriculum name")
                selected_study_ids = st.multiselect(
                    "Reviewed studies to include",
                    [item["study_id"] for item in reviewed_studies],
                    format_func=lambda study_id: next(
                        f"{item['opening_name']} — {item['study_name']}"
                        for item in reviewed_studies
                        if item["study_id"] == study_id
                    ),
                )
                create = st.form_submit_button("Create curriculum")
            if create:
                try:
                    create_opening_curriculum(
                        curriculum_name,
                        selected_study_ids,
                    )
                    st.success("Curriculum created with source attribution retained.")
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))

    curricula = list_opening_curricula()
    view_mode = "Individual studies"
    if curricula:
        view_mode = st.radio(
            "Academy view",
            ["Individual studies", "Combined curriculum"],
            horizontal=True,
        )
    if view_mode == "Combined curriculum":
        curriculum = st.selectbox(
            "Curriculum",
            curricula,
            format_func=lambda item: (
                f"{item['name']} ({item['study_count']} source studies)"
            ),
        )
        sources = get_curriculum_studies(curriculum["curriculum_id"])
        groups = get_curriculum_variation_groups(curriculum["curriculum_id"])
        shared_groups = sum(len(group["sources"]) > 1 for group in groups)
        st.caption(
            f"{len(groups)} distinct source branches; {shared_groups} identical "
            "move sequences are grouped as compatible. Conflicting sequences "
            "remain separate, and each annotation remains attributed to its study."
        )
        with st.expander("Curriculum source map"):
            for index, group in enumerate(groups, start=1):
                st.markdown(
                    f"**Branch {index}** — {len(group['sources'])} source(s)"
                )
                for source in group["sources"]:
                    st.caption(
                        f"{source['opening_name']} — {source['study_name']} / "
                        f"{source['chapter_name']} · {source['source_url']}"
                    )
        study = st.selectbox(
            "Study source to explore",
            sources,
            format_func=lambda item: (
                f"{item['opening_name']} — {item['study_name']}"
            ),
            key=f"curriculum_source:{curriculum['curriculum_id']}",
        )
    else:
        study = st.selectbox(
            "Imported studies",
            studies,
            format_func=lambda item: (
                f"{item['opening_name']} — {item['study_name']} "
                f"({'reviewed' if item['reviewed'] else 'needs review'})"
            ),
            key="selected_opening_study",
        )
    _study_workspace(username, study)
