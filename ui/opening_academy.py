from html import escape
import io
import re
import time
import uuid

import chess
import chess.pgn
import chess.svg
import streamlit as st

from core.chess_com import get_active_username
from core.opening_academy import (
    advance_opponent_mainline,
    create_opening_curriculum,
    fetch_lichess_study,
    get_curriculum_studies,
    get_curriculum_variation_groups,
    get_documented_move_options,
    get_mastery_settings,
    get_opening_chapters,
    get_opening_mastery,
    get_opening_practice_session,
    get_starter_content,
    is_chapter_bookmarked,
    import_lichess_study,
    is_theory_complete,
    is_variation_unlocked,
    list_opening_curricula,
    list_opening_studies,
    list_starter_openings,
    list_variation_lines,
    mark_theory_complete,
    position_for_path,
    record_opening_attempt,
    save_mastery_settings,
    save_opening_practice_session,
    seed_starter_repertoire,
    set_study_reviewed,
    set_chapter_bookmarked,
    set_starter_opening_enabled,
    validate_documented_move,
    validate_repertoire_move,
)
from ui.chessboard_component import interactive_chessboard


def _scope():
    return get_active_username(st.session_state) or "__local__"


def _session_id(username):
    key = f"opening_session_id:{username.casefold()}"
    if key not in st.session_state:
        st.session_state[key] = str(uuid.uuid4())
    return st.session_state[key]


def _board(board, *, size=480, orientation=chess.WHITE, lastmove=None,
           arrows=()):
    svg = chess.svg.board(
        board=board,
        size=size,
        coordinates=True,
        orientation=orientation,
        lastmove=lastmove,
        arrows=arrows,
        colors={
            "square light": "#d8b98b",
            "square dark": "#805b3b",
            "margin": "#262421",
        },
    )
    st.html(f'<div style="width:100%;max-width:{size}px;margin:auto">{svg}</div>')


def _consume_board_event(event, component_key, board, session_state=None):
    if not isinstance(event, dict) or not event.get("eventId"):
        return None
    if session_state is None:
        session_state = st.session_state
    handled_key = f"handled_chessboard_event:{component_key}"
    if session_state.get(handled_key) == event["eventId"]:
        return None
    session_state[handled_key] = event["eventId"]
    if event.get("fen") != board.fen():
        return {"status": "stale_position"}
    try:
        move = chess.Move.from_uci(event.get("uci", ""))
    except (TypeError, ValueError):
        return {"status": "illegal_move"}
    if move not in board.legal_moves:
        return {"status": "illegal_move"}
    return {"status": "legal", "move": move}


def _line_label(line):
    board = chess.Board(line["start_fen"])
    san = []
    for uci in line["moves"]:
        move = chess.Move.from_uci(uci)
        san.append(board.san(move))
        board.push(move)
    return " ".join(san)


def _annotation_marks(comment):
    colors = {"G": "#81b64c", "R": "#df7470", "Y": "#d3b261"}
    arrows = [
        {"from": tail, "to": head, "color": colors[color]}
        for color, tail, head in re.findall(
            r"([GRY])([a-h][1-8])([a-h][1-8])", comment
        )
    ]
    square_list = re.search(r"\[%csl ([^\]]+)\]", comment)
    highlighted = [
        square
        for _, square in re.findall(r"([GRY])([a-h][1-8])", square_list.group(1))
    ] if square_list else []
    return arrows, highlighted


def _import_study_panel():
    st.markdown("#### Import preview")
    st.caption("Review chapter names and source variations before importing.")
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
        preview_submitted = st.form_submit_button("Load import preview")
    if preview_submitted:
        try:
            pgn_text, source_url = (
                (
                    pgn_file.getvalue().decode("utf-8-sig"),
                    (
                        study_id.strip()
                        if study_id.strip().startswith("https://lichess.org/")
                        else f"https://lichess.org/study/{study_id.strip()}"
                    ),
                )
                if pgn_file is not None
                else fetch_lichess_study(study_id)
            )
            preview_games = []
            stream = io.StringIO(pgn_text)
            while game := chess.pgn.read_game(stream):
                exporter = chess.pgn.StringExporter(
                    headers=True,
                    variations=True,
                    comments=True,
                )
                pgn = game.accept(exporter)
                preview_games.append({
                    "name": (
                        game.headers.get("ChapterName")
                        or game.headers.get("Round")
                        or game.headers.get("Event")
                        or f"Chapter {len(preview_games) + 1}"
                    ),
                    "variations": len(list_variation_lines(pgn)),
                })
            if not preview_games:
                raise ValueError("The study export does not contain any chapters")
            st.session_state["opening_import_preview"] = {
                "study_id": study_id,
                "opening_name": opening_name,
                "study_name": study_name,
                "author": author,
                "pgn_text": pgn_text,
                "source_url": source_url,
                "license_info": license_info,
                "permission_status": (
                    "redistribution_permitted"
                    if permission.startswith("I have")
                    else "personal_only"
                ),
                "chapters": preview_games,
            }
        except Exception as error:
            st.error(f"Could not load study preview: {error}")

    preview = st.session_state.get("opening_import_preview")
    if not preview:
        return
    st.markdown(f"**{escape(preview['opening_name'] or 'Untitled opening')}**")
    st.caption(
        f"{preview['study_name'] or 'Lichess study'} · "
        f"{preview['author'] or 'Creator not identified'} · "
        f"{preview['source_url']}"
    )
    for index, chapter in enumerate(preview["chapters"], start=1):
        st.markdown(
            f"{index}. **{escape(chapter['name'])}** · "
            f"{chapter['variations']} documented variations"
        )
    if st.button("Confirm import", key="confirm_lichess_import", type="primary"):
        try:
            imported_id, chapters = import_lichess_study(
                preview["study_id"],
                preview["opening_name"],
                preview["pgn_text"],
                study_name=preview["study_name"] or None,
                author=preview["author"] or None,
                source_url=preview["source_url"],
                license_info=preview["license_info"] or None,
                permission_status=preview["permission_status"],
            )
            st.session_state.pop("opening_import_preview", None)
            st.success(
                f"Imported {chapters} chapter(s) from "
                f"[Lichess Study {imported_id}]"
                f"(https://lichess.org/study/{imported_id})."
            )
            st.info(
                "The imported study needs a quality review before it is "
                "included in your personal curriculum."
            )
            st.rerun()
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


def _practice_snapshot(state):
    return {
        "fen": state["fen"],
        "path": list(state["path"]),
        "opponent_choices": state.get("opponent_choices"),
        "opponent_response": state.get("opponent_response"),
        "opponent_responses": list(state.get("opponent_responses", [])),
        "complete": state.get("complete", False),
        "history_index": state.get("history_index", 0),
    }


def _append_practice_history(state):
    history = state.get("history", [])
    index = state.get("history_index", len(history) - 1)
    history = history[:index + 1]
    history.append(_practice_snapshot(state))
    state["history"] = history
    state["history_index"] = len(history) - 1


def _save_repertoire_practice(username, study, chapter, state):
    save_opening_practice_session(
        username,
        state["session_id"],
        study["study_id"],
        chapter["chapter_id"],
        state["side"],
        state["mode"],
        state["path"],
        state["fen"],
        state["completed_positions"],
        {
            "history": state.get("history", []),
            "history_index": state.get("history_index", 0),
            "feedback": state.get("feedback"),
            "out_of_repertoire": state.get("out_of_repertoire", False),
            "undo_snapshot": state.get("undo_snapshot"),
            "opponent_choices": state.get("opponent_choices"),
            "opponent_response": state.get("opponent_response"),
            "opponent_responses": state.get("opponent_responses", []),
            "complete": state.get("complete", False),
        },
        status="completed" if state.get("complete") else "active",
    )


def _advance_practice_opponent(
    chapter,
    state,
    *,
    prior_moves=(),
    animation_sequence=(),
):
    board = chess.Board(state["fen"])
    user_color = chess.WHITE if state["side"] == "white" else chess.BLACK
    choices = get_documented_move_options(chapter["pgn"], state["path"])
    responses = list(prior_moves)
    animated = list(animation_sequence)
    if board.turn == user_color:
        state["opponent_responses"] = responses
        state["animation_sequence"] = animated
        state["complete"] = not choices
        return
    state["opponent_choices"] = None
    state["opponent_choices"] = {
        "path": list(state["path"]),
        "fen": state["fen"],
        "options": choices,
        "selected_index": 0,
    } if len(choices) > 1 else None
    result = advance_opponent_mainline(
        chapter["pgn"], state["path"], state["fen"], state["side"]
    )
    path = list(state["path"])
    for move in result["moves"]:
        path.append(move["branch_index"])
        state["path"] = path
        state["fen"] = position_for_path(chapter["pgn"], path).fen()
        state["opponent_response"] = move
        responses.append(move)
        state["opponent_responses"] = list(responses)
        animated.append({"uci": move["uci"], "fen": state["fen"]})
        _append_practice_history(state)
    if not result["moves"]:
        state["opponent_response"] = None
    state["opponent_responses"] = responses
    state["animation_sequence"] = animated
    state["complete"] = (
        chess.Board(state["fen"]).turn != user_color
        or not get_documented_move_options(chapter["pgn"], state["path"])
    )
    if state["fen"] not in state["completed_positions"]:
        state["completed_positions"].append(state["fen"])


def _start_repertoire_practice(chapter, side, mode):
    state = {
        "session_id": str(uuid.uuid4()),
        "side": side,
        "mode": mode,
        "path": [],
        "fen": position_for_path(chapter["pgn"], []).fen(),
        "completed_positions": [],
        "history": [],
        "history_index": 0,
        "feedback": None,
        "out_of_repertoire": False,
        "opponent_choices": None,
        "opponent_response": None,
        "opponent_responses": [],
        "animation_sequence": [],
        "complete": False,
    }
    _append_practice_history(state)
    _advance_practice_opponent(chapter, state)
    state["completed_positions"] = [state["fen"]]
    state["history_index"] = len(state["history"]) - 1
    return state


def _restore_practice_session(saved):
    return {
        "session_id": saved["session_id"],
        "side": saved["side"],
        "mode": saved["mode"],
        "path": saved["node_path"],
        "fen": saved["fen"],
        "completed_positions": saved["completed_positions"],
        "history": saved["state"].get("history", []),
        "history_index": saved["state"].get("history_index", 0),
        "feedback": saved["state"].get("feedback"),
        "out_of_repertoire": saved["state"].get("out_of_repertoire", False),
        "undo_snapshot": saved["state"].get("undo_snapshot"),
        "opponent_choices": saved["state"].get("opponent_choices"),
        "opponent_response": saved["state"].get("opponent_response"),
        "opponent_responses": saved["state"].get("opponent_responses", []),
        "animation_sequence": [],
        "complete": saved["state"].get("complete", False),
    }


def _process_repertoire_move(chapter, state, uci):
    result = validate_repertoire_move(
        chapter["pgn"], state["path"], state["fen"], uci
    )
    if result["status"] in {"illegal_move", "illegal_position", "stale_position"}:
        state["feedback"] = {
            "status": result["status"],
            "alternatives": result.get("alternatives", []),
        }
        return

    board = chess.Board(state["fen"])
    user_color = chess.WHITE if state["side"] == "white" else chess.BLACK
    if board.turn != user_color:
        state["feedback"] = {"status": "wait_for_opponent"}
        return
    if state.get("history_index", 0) < len(state.get("history", [])) - 1:
        state["feedback"] = {"status": "viewing_history"}
        return
    if state.get("complete"):
        state["feedback"] = {"status": "complete"}
        return

    state["undo_snapshot"] = _practice_snapshot(state)
    if result["status"] == "not_covered":
        state["fen"] = result["fen"]
        state["out_of_repertoire"] = True
        state["animation_sequence"] = [
            {"uci": result["move"], "fen": result["fen"]},
        ]
        state["feedback"] = {
            "status": "not_covered",
            "move": result["move"],
            "alternatives": result["alternatives"],
        }
        return

    state["path"] = result["path"]
    state["fen"] = result["fen"]
    state["animation_sequence"] = [
        {"uci": result["move"]["uci"], "fen": result["fen"]},
    ]
    state["out_of_repertoire"] = False
    state["feedback"] = {
        "status": "matched",
        "move": result["move"],
    }
    state["opponent_response"] = None
    state["opponent_choices"] = None
    state["opponent_responses"] = []
    state["complete"] = False
    _append_practice_history(state)
    _advance_practice_opponent(
        chapter,
        state,
        animation_sequence=state["animation_sequence"],
    )


def _choose_opponent_branch(chapter, state, selected_index):
    response = state.get("opponent_choices")
    if not response or selected_index == response["selected_index"]:
        return
    options = response["options"]
    if not 0 <= selected_index < len(options):
        return
    selected = options[selected_index]
    state["opponent_response"] = selected
    board = chess.Board(response["fen"])
    board.push_uci(selected["uci"])
    state["path"] = [*response["path"], selected["branch_index"]]
    state["fen"] = board.fen()
    response["selected_index"] = selected_index
    _advance_practice_opponent(
        chapter,
        state,
        prior_moves=(selected,),
        animation_sequence=({"uci": selected["uci"], "fen": state["fen"]},),
    )
    history = state.get("history", [])
    index = state.get("history_index", len(history) - 1)
    if history and index == len(history) - 1:
        history[index] = _practice_snapshot(state)
    else:
        _append_practice_history(state)


def _practice_move_list(chapter, path):
    board = position_for_path(chapter["pgn"], [])
    moves = []
    for index, branch_index in enumerate(path):
        options = get_documented_move_options(chapter["pgn"], path[:index])
        selected = options[branch_index]
        prefix = (
            f"{board.fullmove_number}."
            if board.turn == chess.WHITE
            else f"{board.fullmove_number}..." if index == 0 else ""
        )
        moves.append(f"{prefix} {selected['san']}".strip())
        board.push_uci(selected["uci"])
    return " ".join(moves) or "Starting position"


def _show_practice_explanation(mode, feedback_status):
    return mode == "guided" or feedback_status in {
        "matched", "not_covered", "illegal_move"
    }


def _opening_workspace_layout():
    st.markdown(
        """
        <style>
        @media (min-width: 901px) {
          body:has(.cm-opening-workspace-marker) [data-testid="stMain"] {
            height: calc(100vh - 2.8rem);
            overflow: hidden;
          }
          body:has(.cm-opening-workspace-marker) [data-testid="stMainBlockContainer"] {
            height: 100%;
            min-height: 0;
            overflow: hidden;
            padding-top: .35rem;
            padding-bottom: .35rem;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] > div[data-testid="stVerticalBlock"] {
            height: 100%;
            min-height: 0;
            display: flex;
            flex-direction: column;
            gap: .35rem;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] > div[data-testid="stVerticalBlock"]
            > [data-testid="stLayoutWrapper"]:has(> .stHorizontalBlock > .stColumn:nth-child(3)) {
            flex: 1 1 0%;
            min-height: 0;
            overflow: hidden;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] [data-testid="stHorizontalBlock"]:has(> .stColumn:nth-child(3)) {
            flex: 1 1 0;
            height: 100%;
            min-height: 0;
            align-items: stretch;
            overflow: hidden;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] .stColumn {
            height: 100%;
            max-height: 100%;
            min-height: 0;
            overflow: hidden;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] .stColumn > [data-testid="stVerticalBlock"] {
            height: 100%;
            max-height: 100%;
            min-height: 0;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] [data-testid="stVerticalBlockBorderWrapper"] {
            height: 100%;
            min-height: 0;
            max-height: 100%;
            overflow-y: auto;
            scrollbar-width: none;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] h1 {
            font-size: 1.65rem;
            margin: .1rem 0;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] .cm-eyebrow {
            display: none;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] [data-testid="stCaptionContainer"] {
            margin: 0;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] [data-testid="stVerticalBlockBorderWrapper"]::-webkit-scrollbar {
            display: none;
          }
          body:has(.cm-opening-workspace-marker) .cm-move-strip {
            max-height: 86px;
            overflow-y: auto;
            scrollbar-width: none;
          }
          body:has(.cm-opening-workspace-marker) iframe {
            max-width: 100%;
            border: 0;
          }
        }
        @media (max-width: 900px) {
          body:has(.cm-opening-workspace-marker) [data-testid="stMain"] {
            overflow-y: auto;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] [data-testid="stHorizontalBlock"]:has(> .stColumn:nth-child(3)) {
            display: grid;
            grid-template-columns: minmax(0, 1fr);
            overflow: visible;
          }
          body:has(.cm-opening-workspace-marker)
            [data-testid="stMainBlockContainer"] .stColumn {
            width: 100%;
            min-width: 0;
          }
        }
        </style>
        <span class="cm-opening-workspace-marker" aria-hidden="true"></span>
        """,
        unsafe_allow_html=True,
    )


def _repertoire_practice_view(username, study, chapter, chapters):
    key = (
        f"repertoire_practice:{username.casefold()}:"
        f"{study['study_id']}:{chapter['chapter_id']}"
    )
    state = st.session_state.get(key)
    saved = get_opening_practice_session(
        username, study["study_id"], chapter["chapter_id"]
    )
    starter = get_starter_content(study["study_id"])
    if (
        state
        and not state.get("out_of_repertoire")
        and state.get("history_index", 0) >= len(state.get("history", [])) - 1
        and not state.get("complete")
    ):
        user_color = chess.WHITE if state["side"] == "white" else chess.BLACK
        if chess.Board(state["fen"]).turn != user_color:
            _advance_practice_opponent(chapter, state)
            _save_repertoire_practice(username, study, chapter, state)

    left, centre, right = st.columns([.72, 2.4, .9], gap="medium")
    with left:
        with st.container(border=True):
            st.markdown("#### Opening & chapter")
            for item in chapters:
                st.button(
                    item["chapter_name"],
                    key=f"practice_chapter:{study['study_id']}:{item['chapter_id']}",
                    type="primary" if item["chapter_id"] == chapter["chapter_id"] else "secondary",
                    use_container_width=True,
                    on_click=lambda chapter_id=item["chapter_id"]: st.session_state.__setitem__(
                        f"opening_chapter:{study['study_id']}", chapter_id
                    ),
                )
            st.markdown("#### Available variations")
            for index, line in enumerate(list_variation_lines(chapter["pgn"]), 1):
                label = "Main line" if all(branch == 0 for branch in line["path"]) else "Alternative"
                st.caption(f"{index}. {label} · {_line_label(line)}")
            if state:
                st.markdown("#### Progress")
                st.progress(
                    min(1.0, len(state["completed_positions"]) / max(1, len(list_variation_lines(chapter["pgn"])))),
                    text=f"{len(state['completed_positions'])} positions visited",
                )

    if state is None:
        with centre:
            with st.container(border=True):
                st.markdown("#### Play against your repertoire")
                default_side = starter["side"] if starter else "white"
                side = st.radio(
                    "Play as",
                    ["white", "black"],
                    index=0 if default_side == "white" else 1,
                    format_func=str.title,
                    horizontal=True,
                    key=f"practice_side:{study['study_id']}:{chapter['chapter_id']}",
                )
                mode = st.radio(
                    "Practice mode",
                    ["guided", "test"],
                    format_func=lambda value: (
                        "Guided Practice" if value == "guided" else "Test Mode"
                    ),
                    horizontal=True,
                    key=f"practice_mode:{study['study_id']}:{chapter['chapter_id']}",
                )
                if saved and st.button(
                    f"Resume saved session · {saved['side'].title()} · "
                    f"{saved['mode'].title()}",
                    key=f"resume_repertoire:{key}",
                    type="primary",
                    use_container_width=True,
                ):
                    state = _restore_practice_session(saved)
                    st.session_state[key] = state
                    st.rerun()
                if st.button(
                    "Start Practice",
                    key=f"start_repertoire:{key}",
                    type="primary",
                    use_container_width=True,
                ):
                    state = _start_repertoire_practice(
                        chapter, side, mode
                    )
                    st.session_state[key] = state
                    _save_repertoire_practice(username, study, chapter, state)
                    st.rerun()
                if mode == "guided":
                    st.info("Guided Practice shows repertoire hints and source annotations.")
                else:
                    st.info("Test Mode hides annotations until you complete or miss a position.")
        with right:
            if starter and mode == "guided":
                st.markdown("#### Opening plan")
                st.markdown(escape(starter["explanation"]))
            elif mode == "test":
                st.caption("Test Mode keeps opening explanations hidden until a position is completed or missed.")
            else:
                st.caption("Start a practice session to play this imported chapter.")
        return

    if state.get("opponent_choices"):
        response = state["opponent_choices"]
        if len(response["options"]) > 1:
            selection_key = f"opponent_branch:{state['session_id']}:{len(response['path'])}"
            selected = st.selectbox(
                "Opponent response variation",
                range(len(response["options"])),
                index=response["selected_index"],
                format_func=lambda index: (
                    f"{'Main line' if index == 0 else 'Alternative'} · "
                    f"{response['options'][index]['san']}"
                ),
                key=selection_key,
            )
            if selected != response["selected_index"]:
                _choose_opponent_branch(chapter, state, selected)
                _save_repertoire_practice(username, study, chapter, state)
                st.rerun()

    with centre:
        with st.container(border=True):
            st.markdown(f"#### {chapter['chapter_name']}")
            if state.get("out_of_repertoire"):
                board = chess.Board(state["fen"])
            else:
                board = position_for_path(chapter["pgn"], state["path"])
                if board.fen() != state["fen"]:
                    raise ValueError(
                        "Saved practice FEN no longer matches its PGN node."
                    )
            user_color = chess.WHITE if state["side"] == "white" else chess.BLACK
            history = state.get("history", [])
            history_index = state.get("history_index", 0)
            can_play = (
                board.turn == user_color
                and history_index >= len(history) - 1
                and not state.get("out_of_repertoire")
                and not state.get("complete")
            )
            feedback = state.get("feedback") or {}
            show_annotations = _show_practice_explanation(
                state["mode"], feedback.get("status")
            )
            annotation_move = (
                state.get("opponent_response") or feedback.get("move") or {}
            )
            arrows, highlighted = (
                _annotation_marks(annotation_move.get("comment", ""))
                if show_annotations
                else ([], [])
            )
            component_key = f"repertoire_board:{state['session_id']}"
            event = interactive_chessboard(
                board,
                key=component_key,
                orientation=(
                    chess.BLACK if state["side"] == "black" else chess.WHITE
                ),
                arrows=arrows,
                highlighted_squares=highlighted,
                allow_moves=can_play,
                animate_moves=True,
                animation_sequence=state.pop("animation_sequence", []),
            )
            board_event = _consume_board_event(event, component_key, board)
            if board_event:
                if board_event["status"] == "legal" and can_play:
                    _process_repertoire_move(
                        chapter, state, board_event["move"].uci()
                    )
                    _save_repertoire_practice(username, study, chapter, state)
                    st.rerun()
                elif board_event["status"] == "legal":
                    state["feedback"] = {"status": "wait_for_opponent"}
                    _save_repertoire_practice(username, study, chapter, state)
                    st.rerun()
                elif board_event["status"] != "legal":
                    state["feedback"] = {"status": board_event["status"]}
                    _save_repertoire_practice(username, study, chapter, state)
                    st.rerun()
            st.markdown(
                '<div class="cm-move-strip">'
                + escape(_practice_move_list(chapter, state["path"]))
                + "</div>",
                unsafe_allow_html=True,
            )
            previous, following, reset, undo = st.columns(4)
            if previous.button(
                "← Previous",
                key=f"practice_previous:{state['session_id']}",
                disabled=history_index <= 0 or state.get("out_of_repertoire", False),
            ):
                state["history_index"] = history_index - 1
                saved_position = history[state["history_index"]]
                state["fen"], state["path"] = saved_position["fen"], saved_position["path"]
                state["opponent_choices"] = saved_position.get("opponent_choices")
                state["opponent_response"] = saved_position.get("opponent_response")
                state["opponent_responses"] = saved_position.get(
                    "opponent_responses", []
                )
                state["animation_sequence"] = []
                state["complete"] = saved_position.get("complete", False)
                _save_repertoire_practice(username, study, chapter, state)
                st.rerun()
            if following.button(
                "Next →",
                key=f"practice_next:{state['session_id']}",
                disabled=history_index >= len(history) - 1,
            ):
                state["history_index"] = history_index + 1
                saved_position = history[state["history_index"]]
                state["fen"], state["path"] = saved_position["fen"], saved_position["path"]
                state["opponent_choices"] = saved_position.get("opponent_choices")
                state["opponent_response"] = saved_position.get("opponent_response")
                state["opponent_responses"] = saved_position.get(
                    "opponent_responses", []
                )
                state["animation_sequence"] = []
                state["complete"] = saved_position.get("complete", False)
                _save_repertoire_practice(username, study, chapter, state)
                st.rerun()
            if reset.button("Reset", key=f"practice_reset:{state['session_id']}"):
                state = _start_repertoire_practice(
                    chapter, state["side"], state["mode"]
                )
                st.session_state[key] = state
                _save_repertoire_practice(username, study, chapter, state)
                st.rerun()
            if undo.button(
                "Undo move",
                key=f"practice_undo:{state['session_id']}",
                disabled=not state.get("undo_snapshot") and not state.get("out_of_repertoire"),
            ):
                snapshot = state.get("undo_snapshot")
                if snapshot:
                    state["fen"], state["path"] = snapshot["fen"], snapshot["path"]
                    state["opponent_choices"] = snapshot.get("opponent_choices")
                    state["opponent_response"] = snapshot.get("opponent_response")
                    state["opponent_responses"] = snapshot.get(
                        "opponent_responses", []
                    )
                    state["animation_sequence"] = []
                    state["history_index"] = snapshot.get(
                        "history_index", state.get("history_index", 0)
                    )
                state["out_of_repertoire"] = False
                state["feedback"] = None
                state["undo_snapshot"] = None
                _save_repertoire_practice(username, study, chapter, state)
                st.rerun()
            st.caption(
                f"Position {history_index + 1} / {max(1, len(history))} · "
                f"{len(state['completed_positions'])} completed/visited"
            )

    with right:
        st.markdown("#### Practice feedback")
        status = feedback.get("status")
        if status == "illegal_move":
            st.error("Illegal chess move. Choose a legal highlighted move.")
        elif status == "stale_position":
            st.warning("The board changed before this move was received. Try again.")
        elif status == "not_covered":
            st.warning("That is a legal chess move, but it is not covered by this study position.")
            if feedback.get("alternatives"):
                st.markdown("Available repertoire moves:")
                for option in feedback["alternatives"]:
                    st.caption(f"{option['san']} · {option['comment'] or 'No source annotation'}")
        elif status == "matched":
            st.success(f"Repertoire move accepted · {feedback['move']['san']}")
        elif status == "wait_for_opponent":
            st.info("The opponent response is played automatically from the study.")
        elif status == "viewing_history":
            st.info("Return to the latest position before continuing the practice.")

        reveal = _show_practice_explanation(state["mode"], status)
        if reveal:
            if state["mode"] == "guided":
                st.markdown("#### Position instruction")
                st.write(
                    starter["explanation"]
                    if starter
                    else "Choose a move documented at this PGN node."
                )
                if not state.get("out_of_repertoire"):
                    options = get_documented_move_options(
                        chapter["pgn"], state["path"]
                    )
                    if options:
                        st.caption(
                            "Hint: " + ", ".join(option["san"] for option in options)
                        )
            move = feedback.get("move")
            if move and move.get("comment"):
                st.markdown("#### Study annotation")
                st.write(move["comment"])
            opponent_moves = state.get("opponent_responses") or (
                [state["opponent_response"]]
                if state.get("opponent_response")
                else []
            )
            if opponent_moves:
                st.markdown("#### Opponent response")
                for opponent_move in opponent_moves:
                    st.write(opponent_move["san"])
                    if opponent_move.get("comment"):
                        st.write(opponent_move["comment"])
            if status == "not_covered" and feedback.get("alternatives"):
                st.markdown("#### Try a repertoire alternative")
                for option in feedback["alternatives"]:
                    if st.button(
                        f"Play {option['san']}",
                        key=f"practice_alt:{state['session_id']}:{option['uci']}",
                    ):
                        _process_repertoire_move(chapter, state, option["uci"])
                        _save_repertoire_practice(username, study, chapter, state)
                        st.rerun()
        elif state["mode"] == "test":
            st.info("Annotations and explanations are hidden until this position is completed or missed.")
        if state.get("complete"):
            st.success("The selected source branch is complete.")


def _study_workspace(username, study):
    st.markdown('<div class="cm-eyebrow">Opening study</div>', unsafe_allow_html=True)
    st.title(f"{study['opening_name']} — {study['study_name']}")
    source_url = str(study.get("source_url") or "")
    if source_url.startswith("https://"):
        st.caption(f"Source · {source_url}")
    st.caption(
        f"By {study.get('author') or 'Creator not identified'} · "
        f"{'Reviewed' if study['reviewed'] else 'Needs review'} · "
        f"{study['permission_status']}"
    )
    chapters = get_opening_chapters(study["study_id"])
    if not chapters:
        st.info("No chapters are available for this study.")
        return
    chapter_key = f"opening_chapter:{study['study_id']}"
    chapter_ids = [chapter["chapter_id"] for chapter in chapters]
    if st.session_state.get(chapter_key) not in chapter_ids:
        st.session_state[chapter_key] = chapter_ids[0]
    chapter_lookup = {item["chapter_id"]: item for item in chapters}
    chapter = chapter_lookup[st.session_state[chapter_key]]
    lines = list_variation_lines(chapter["pgn"])
    if not lines:
        st.info("This source chapter contains no variation lines.")
        return
    learning_modes = ["Study", "Play against my repertoire"]
    if study["reviewed"]:
        learning_modes.append("Recall practice")
    mode = st.radio(
        "Learning mode",
        learning_modes,
        horizontal=True,
        key=f"learning_mode:{study['study_id']}:{chapter['chapter_id']}",
        label_visibility="collapsed",
    )
    if mode == "Play against my repertoire":
        _opening_workspace_layout()
        _repertoire_practice_view(username, study, chapter, chapters)
        return
    if mode == "Recall practice":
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
        with st.expander("Chapter and variation progress"):
            _study_progress(username, study, chapter, lines)
        return

    _opening_workspace_layout()
    left, centre, right = st.columns([.72, 2.4, .9], gap="medium")
    with left:
        with st.container(border=True):
            st.markdown("#### Chapters")
            chapter_query = st.text_input(
                "Find a chapter",
                placeholder="Search chapters",
                key=f"chapter_search:{study['study_id']}",
                label_visibility="collapsed",
            ).casefold()
            visible_chapters = [
                item for item in chapters
                if chapter_query in item["chapter_name"].casefold()
            ]
            for index, item in enumerate(visible_chapters, start=1):
                chapter_lines = list_variation_lines(item["pgn"])
                complete = bool(chapter_lines) and all(
                    is_theory_complete(
                        username,
                        study["study_id"],
                        item["chapter_id"],
                        line["variation_key"],
                    )
                    for line in chapter_lines
                )
                bookmarked = is_chapter_bookmarked(
                    username,
                    study["study_id"],
                    item["chapter_id"],
                )
                marker = "★" if bookmarked else "✓" if complete else f"{index:02d}"
                st.button(
                    f"{marker}  {item['chapter_name']}",
                    key=f"open_chapter:{study['study_id']}:{item['chapter_id']}",
                    type="primary" if item["chapter_id"] == chapter["chapter_id"] else "secondary",
                    use_container_width=True,
                    on_click=lambda chapter_id=item["chapter_id"]: st.session_state.__setitem__(
                        chapter_key, chapter_id
                    ),
                )
            if not visible_chapters:
                st.caption("No chapter matches that search.")

            line_index = st.selectbox(
                "Main lines & variations",
                range(len(lines)),
                format_func=lambda index: (
                    f"Line {index + 1} · {_line_label(lines[index])}"
                ),
                key=f"study_line:{study['study_id']}:{chapter['chapter_id']}",
            )
            bookmarked = is_chapter_bookmarked(
                username,
                study["study_id"],
                chapter["chapter_id"],
            )
            if st.button(
                "★ Bookmarked" if bookmarked else "☆ Bookmark chapter",
                key=f"bookmark_chapter:{study['study_id']}:{chapter['chapter_id']}",
                use_container_width=True,
            ):
                set_chapter_bookmarked(
                    username,
                    study["study_id"],
                    chapter["chapter_id"],
                    not bookmarked,
                )
                st.rerun()
            if chapter.get("eco"):
                st.caption(f"ECO · {chapter['eco']}")

    line = lines[line_index]
    step_key = (
        f"study_step:{study['study_id']}:{chapter['chapter_id']}:{line_index}"
    )
    max_step = len(line["moves"])
    step = min(max(int(st.session_state.get(step_key, 0)), 0), max_step)
    board = chess.Board(line["start_fen"])
    move_san = []
    comments = []
    for ply, branch_index in enumerate(line["path"][:step]):
        choices = get_documented_move_options(
            chapter["pgn"],
            line["path"][:ply],
        )
        selected = choices[branch_index]
        move_san.append(selected["san"])
        board.push_uci(selected["uci"])
        if selected["comment"]:
            comments.append((ply, selected["san"], selected["comment"]))

    starter = get_starter_content(study["study_id"])
    annotation_arrows, highlighted_squares = (
        _annotation_marks(comments[-1][2]) if comments else ([], [])
    )

    with centre:
        with st.container(border=True):
            st.markdown(f"#### {chapter['chapter_name']}")
            orientation = (
                chess.BLACK if starter and starter["side"] == "black"
                else chess.WHITE
            )
            board_component_key = (
                f"study_board:{study['study_id']}:{chapter['chapter_id']}:{line_index}"
            )
            board_event = interactive_chessboard(
                board,
                key=board_component_key,
                orientation=orientation,
                arrows=annotation_arrows,
                highlighted_squares=highlighted_squares,
                animate_moves=True,
            )
            submitted_move = _consume_board_event(
                board_event, board_component_key, board
            )
            if submitted_move:
                if submitted_move["status"] == "stale_position":
                    st.warning("The board position changed. Try the move again.")
                elif submitted_move["status"] == "illegal_move":
                    st.warning("Python rejected this illegal chess move.")
                else:
                    options = get_documented_move_options(
                        chapter["pgn"], line["path"][:step]
                    )
                    expected = (
                        options[line["path"][step]]
                        if step < len(line["path"])
                        else None
                    )
                    if expected and submitted_move["move"].uci() == expected["uci"]:
                        st.session_state[step_key] = step + 1
                        st.session_state.pop(
                            f"study_board_feedback:{board_component_key}", None
                        )
                        st.rerun()
                    else:
                        st.session_state[
                            f"study_board_feedback:{board_component_key}"
                        ] = "Legal chess move, but not in the selected study line."
            feedback = st.session_state.get(
                f"study_board_feedback:{board_component_key}"
            )
            if feedback:
                st.info(feedback)
            previous, following, reset, counter = st.columns([.75, .75, .75, 1.3])
            if previous.button(
                "←",
                key=f"study_prev:{step_key}",
                disabled=step == 0,
                help="Previous position",
            ):
                st.session_state[step_key] = step - 1
                st.rerun()
            if following.button(
                "→",
                key=f"study_next:{step_key}",
                disabled=step == max_step,
                help="Next position",
            ):
                st.session_state[step_key] = step + 1
                st.rerun()
            if reset.button("Reset", key=f"study_reset:{step_key}"):
                st.session_state[step_key] = 0
                st.rerun()
            counter.caption(f"Position {step} / {max_step}")
            st.slider(
                "Move navigation",
                min_value=0,
                max_value=max_step,
                key=step_key,
                label_visibility="collapsed",
            )
            start_board = chess.Board(line["start_fen"])
            start_white = start_board.turn == chess.WHITE
            start_number = start_board.fullmove_number
            move_text = []
            for index, san in enumerate(move_san):
                number = start_number + (
                    index // 2 if start_white else (index + 1) // 2
                )
                if not start_white and index == 0:
                    move_text.append(f"{number}... {san}")
                elif start_white and index % 2 == 0:
                    move_text.append(f"{number}. {san}")
                elif not start_white and index % 2 == 1:
                    move_text.append(f"{number}. {san}")
                else:
                    move_text.append(san)
            st.markdown(
                '<div class="cm-move-strip">'
                + escape("  ".join(move_text) or "Starting position")
                + "</div>",
                unsafe_allow_html=True,
            )

    with right:
        with st.container(border=True):
            st.markdown("#### Lesson")
            st.markdown(f"**{chapter['chapter_name']}**")
            if not study["reviewed"]:
                st.warning(
                    "This imported study needs a quality review. Recall "
                    "practice remains unavailable until it is reviewed."
                )
            if starter:
                st.markdown(escape(starter["explanation"]))
                st.markdown("**Common plans**")
                for plan in starter["plans"]:
                    st.markdown(f"- {escape(plan)}")
            if comments:
                st.markdown("**Source annotations**")
                for ply, san, comment in comments:
                    number = chess.Board(line["start_fen"]).fullmove_number + ply // 2
                    prefix = f"{number}. " if ply % 2 == 0 else f"{number}... "
                    st.markdown(
                        f"**{prefix}{escape(san)}** — {escape(comment)}",
                        unsafe_allow_html=True,
                    )
            else:
                st.caption("Source annotations appear here as you step through the line.")
            if chapter.get("eco"):
                st.caption(f"ECO · {chapter['eco']}")
            if is_theory_complete(
                username,
                study["study_id"],
                chapter["chapter_id"],
                line["variation_key"],
            ):
                st.success("This variation's theory is complete.")
            elif step == max_step and st.button(
                "Mark variation complete",
                key=f"complete_theory:{study['study_id']}:{chapter['chapter_id']}:{line['variation_key']}",
                use_container_width=True,
            ):
                mark_theory_complete(
                    username,
                    study["study_id"],
                    chapter["chapter_id"],
                    line["variation_key"],
                )
                st.rerun()
            if not study["reviewed"] and st.button(
                "I reviewed this study",
                key=f"review_study:{study['study_id']}",
                use_container_width=True,
            ):
                set_study_reviewed(study["study_id"], True)
                st.rerun()
            with st.expander("Source and attribution"):
                st.caption(f"Creator · {study.get('author') or 'Not identified in source'}")
                st.caption(f"Imported · {study['imported_at']}")
                st.caption(
                    f"Permission · {study['permission_status']} · "
                    f"{study.get('license_info') or 'No license information recorded'}"
                )
    if study["reviewed"]:
        with st.expander("Variation mastery and spaced-review progress"):
            _study_progress(username, study, chapter, lines)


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


def _opening_card_progress(username, study, chapters):
    variations = []
    for chapter in chapters:
        for line in list_variation_lines(chapter["pgn"]):
            theory_complete = is_theory_complete(
                username,
                study["study_id"],
                chapter["chapter_id"],
                line["variation_key"],
            )
            mastery = (
                get_opening_mastery(
                    username,
                    study["study_id"],
                    chapter["chapter_id"],
                    line["variation_key"],
                )
                if theory_complete
                else None
            )
            variations.append({
                "theory_complete": theory_complete,
                "mastered": bool(mastery and mastery["mastered"]),
            })
    return {
        "chapters": len(chapters),
        "variations": len(variations),
        "completed": sum(item["theory_complete"] for item in variations),
        "mastered": sum(item["mastered"] for item in variations),
    }


def _opening_card_data(username):
    starters = {
        item["study_id"]: item
        for item in list_starter_openings(username, include_disabled=True)
    }
    cards = []
    for study in list_opening_studies():
        starter = starters.get(study["study_id"])
        chapters = get_opening_chapters(study["study_id"])
        lines = [
            line
            for chapter in chapters
            for line in list_variation_lines(chapter["pgn"])
        ]
        cards.append({
            "study": study,
            "starter": starter,
            "chapters": chapters,
            "lines": lines,
            "side": starter["side"] if starter else None,
            "difficulty": "Beginner" if starter else "Not rated",
            "description": (
                starter["explanation"]
                if starter
                else f"Personal study · {study['study_name']}"
            ),
            "enabled": starter["enabled"] if starter else True,
            "progress": _opening_card_progress(username, study, chapters),
        })
    return cards


def _card_preview_board(card):
    if not card["lines"]:
        return
    board = chess.Board(card["lines"][0]["start_fen"])
    last_move = None
    for move in card["lines"][0]["moves"][:6]:
        last_move = chess.Move.from_uci(move)
        board.push_uci(move)
    svg = chess.svg.board(
        board=board,
        size=132,
        coordinates=False,
        orientation=chess.BLACK if card["side"] == "black" else chess.WHITE,
        lastmove=last_move,
    )
    st.html(f'<div style="width:100%;max-width:132px;margin:auto">{svg}</div>')


def _render_opening_card(username, card):
    study = card["study"]
    progress = card["progress"]
    completion = (
        progress["completed"] / progress["variations"]
        if progress["variations"]
        else 0
    )
    main_moves = (
        " ".join(_line_label(card["lines"][0]).split()[:10])
        if card["lines"]
        else "No moves available"
    )
    with st.container(border=True):
        image, details = st.columns([.55, 1.45], vertical_alignment="center")
        with image:
            _card_preview_board(card)
        with details:
            category = card["side"].title() if card["side"] else "Personal study"
            st.markdown(
                f'<span class="cm-badge">{escape(category)}</span> '
                f'<span class="cm-badge">{escape(card["difficulty"])}</span>',
                unsafe_allow_html=True,
            )
            st.markdown(f"### {escape(study['opening_name'])}")
            st.caption(
                f"{len(card['chapters'])} chapters · "
                f"{progress['variations']} lines · "
                f"{progress['mastered']} mastered"
            )
        st.markdown(escape(card["description"]))
        st.caption(f"Main line · {escape(main_moves)}")
        st.progress(completion, text=f"Learning progress · {completion:.0%}")
        if card["starter"] and not card["enabled"]:
            st.caption("Not currently in your active repertoire.")
        if st.button(
            "Learn Opening" if card["enabled"] else "Enable and Learn",
            key=f"learn_opening:{username.casefold()}:{study['study_id']}",
            type="primary",
            use_container_width=True,
        ):
            if card["starter"] and not card["enabled"]:
                set_starter_opening_enabled(username, study["study_id"], True)
            st.session_state["opening_selected_study_id"] = study["study_id"]
            st.rerun()


def _starter_repertoire_panel(username):
    starters = list_starter_openings(username, include_disabled=True)
    if not starters:
        return
    with st.expander("Manage starter repertoire"):
        st.caption("Choose which original beginner openings are active.")
        for side in ("white", "black"):
            st.markdown(f"**{side.title()}**")
            for starter in (item for item in starters if item["side"] == side):
                enabled = st.checkbox(
                    starter["opening_name"],
                    value=starter["enabled"],
                    key=f"starter_enabled:{username.casefold()}:{starter['study_id']}",
                )
                if enabled != starter["enabled"]:
                    set_starter_opening_enabled(
                        username,
                        starter["study_id"],
                        enabled,
                    )
                    st.rerun()


def _curriculum_panel(studies, starter_ids):
    reviewed = [
        item for item in studies
        if item["reviewed"] and item["study_id"] not in starter_ids
    ]
    curricula = list_opening_curricula()
    with st.expander("Study collections and curricula"):
        if reviewed:
            with st.form("create_opening_curriculum"):
                name = st.text_input("Curriculum name")
                selected = st.multiselect(
                    "Reviewed studies to include",
                    [item["study_id"] for item in reviewed],
                    format_func=lambda study_id: next(
                        f"{item['opening_name']} — {item['study_name']}"
                        for item in reviewed
                        if item["study_id"] == study_id
                    ),
                )
                create = st.form_submit_button("Create curriculum")
            if create:
                try:
                    create_opening_curriculum(name, selected)
                    st.success("Curriculum created with source attribution retained.")
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))
        if not curricula:
            st.caption("Reviewed study collections will appear here.")
            return
        curriculum = st.selectbox(
            "Curriculum",
            curricula,
            format_func=lambda item: (
                f"{item['name']} ({item['study_count']} source studies)"
            ),
        )
        sources = get_curriculum_studies(curriculum["curriculum_id"])
        groups = get_curriculum_variation_groups(curriculum["curriculum_id"])
        shared = sum(len(group["sources"]) > 1 for group in groups)
        st.caption(
            f"{len(groups)} distinct source branches · {shared} compatible shared "
            "lines. Conflicting lines and annotations remain separate."
        )
        for index, group in enumerate(groups, start=1):
            with st.expander(f"Branch {index} · {len(group['sources'])} source(s)"):
                for source in group["sources"]:
                    st.caption(
                        f"{source['opening_name']} — {source['study_name']} / "
                        f"{source['chapter_name']} · {source['source_url']}"
                    )
        if sources:
            study = st.selectbox(
                "Study source",
                sources,
                format_func=lambda item: (
                    f"{item['opening_name']} — {item['study_name']}"
                ),
                key=f"curriculum_source:{curriculum['curriculum_id']}",
            )
            if st.button("Open source study", key="open_curriculum_source"):
                st.session_state["opening_selected_study_id"] = study["study_id"]
                st.rerun()


@st.dialog("Add My Own Study")
def _show_import_dialog():
    _import_study_panel()


def show_opening_academy():
    username = _scope()
    seed_starter_repertoire(username)
    studies = list_opening_studies()
    selected_id = st.session_state.get("opening_selected_study_id")
    selected_study = next(
        (item for item in studies if item["study_id"] == selected_id),
        None,
    )
    if selected_study:
        if st.button("← Opening library", key="opening_library_back"):
            st.session_state.pop("opening_selected_study_id", None)
            st.rerun()
        _study_workspace(username, selected_study)
        return

    st.markdown('<div class="cm-eyebrow">Build your repertoire</div>', unsafe_allow_html=True)
    st.title("Opening Academy")
    st.caption("Study source-backed lines, learn practical plans, and build recall.")
    search_col, filter_col, import_col = st.columns(
        [2, 1, 1.05],
        vertical_alignment="bottom",
    )
    with search_col:
        query = st.text_input(
            "Search openings",
            placeholder="Search opening names or ideas",
            key="opening_library_search",
        ).strip().casefold()
    with filter_col:
        difficulty = st.selectbox(
            "Difficulty",
            ["All levels", "Beginner", "Not rated"],
            key="opening_library_difficulty",
        )
    with import_col:
        if st.button(
            "＋ Add My Own Study",
            key="open_own_study_import",
            use_container_width=True,
        ):
            st.session_state["show_opening_import_dialog"] = True
            st.rerun()
    if st.session_state.pop("show_opening_import_dialog", False):
        _show_import_dialog()

    category = st.radio(
        "Opening category",
        ["All openings", "White", "Black"],
        horizontal=True,
        key="opening_library_side",
        label_visibility="collapsed",
    )
    cards = _opening_card_data(username)
    if not cards:
        st.info("No openings are available yet. Add a Lichess Study to get started.")
        return
    continue_card = next(
        (
            card for card in cards
            if card["progress"]["completed"] > 0
            and card["progress"]["completed"] < card["progress"]["variations"]
        ),
        cards[0],
    )
    st.markdown("### Continue learning")
    with st.container(border=True):
        title, action = st.columns([3, 1], vertical_alignment="center")
        with title:
            st.markdown(f"**{continue_card['study']['opening_name']}**")
            st.caption(
                f"{continue_card['progress']['completed']} of "
                f"{continue_card['progress']['variations']} lines studied · "
                f"{continue_card['progress']['mastered']} mastered"
            )
        with action:
            if st.button(
                "Continue Learning",
                key="continue_opening_learning",
                type="primary",
                use_container_width=True,
            ):
                st.session_state["opening_selected_study_id"] = (
                    continue_card["study"]["study_id"]
                )
                st.rerun()

    visible = []
    for card in cards:
        if category != "All openings" and card["side"] != category.casefold():
            continue
        if difficulty != "All levels" and card["difficulty"] != difficulty:
            continue
        searchable = (
            f"{card['study']['opening_name']} {card['description']} "
            f"{card['study']['study_name']}"
        ).casefold()
        if query and query not in searchable:
            continue
        visible.append(card)
    st.markdown(f"### Opening library · {len(visible)}")
    if not visible:
        st.info("No openings match those filters.")
    for start in range(0, len(visible), 3):
        columns = st.columns(3)
        for column, card in zip(columns, visible[start:start + 3]):
            with column:
                _render_opening_card(username, card)

    _mastery_settings_panel(username)
    _starter_repertoire_panel(username)
    starter_ids = {
        item["study_id"]
        for item in list_starter_openings(username, include_disabled=True)
    }
    _curriculum_panel(studies, starter_ids)
