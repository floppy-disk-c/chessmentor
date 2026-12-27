import time
import uuid

import chess
import chess.svg
import streamlit as st

from core.chess_com import get_active_username
from core.lichess_api import (
    LichessApiError,
    configured_token,
    validate_token,
    submit_puzzle_result,
)
from core.puzzle_training import (
    PuzzleAttempt,
    PuzzleSelectionError,
    elapsed_ms,
    finalize_puzzle_attempt,
    get_lichess_connection,
    get_marked_puzzles,
    get_puzzle_attempt_history,
    get_puzzle_difficulty_history,
    get_puzzle_history,
    get_puzzle_history_entry,
    get_puzzle_progress,
    get_puzzle_rating_preferences,
    list_puzzle_themes,
    record_puzzle_attempt,
    record_puzzle_revisit,
    save_lichess_connection,
    save_puzzle_rating_preferences,
    select_lichess_puzzle,
    set_lichess_rating_updates,
    set_lichess_submission_result,
    set_puzzle_marked,
)


def _account_scope():
    return get_active_username(st.session_state) or "__local__"


def _state_key(name, username):
    return f"{name}:{username.casefold()}"


def _session_id(username):
    key = _state_key("puzzle_session_id", username)
    if key not in st.session_state:
        st.session_state[key] = str(uuid.uuid4())
    return st.session_state[key]


def _token(username):
    try:
        secrets = st.secrets
    except Exception:
        secrets = {}
    return configured_token(username, secrets)


def _render_board(board):
    svg = chess.svg.board(
        board=board,
        size=480,
        orientation=board.turn,
        coordinates=True,
        colors={
            "square light": "#d8b98b",
            "square dark": "#805b3b",
            "margin": "#262421",
        },
    )
    st.html(f'<div style="width:100%;max-width:480px;margin:auto">{svg}</div>')


def _connect_panel(username, token):
    connection = get_lichess_connection(username)
    with st.expander("Connect Lichess account", expanded=connection is None):
        st.markdown(
            "Configure a personal access token in Streamlit secrets or the "
            "server environment. ChessMentor never saves tokens in SQLite. "
            "The token must include **puzzle:read**; add **puzzle:write** only "
            "if you enable rating updates below."
        )
        st.code(
            '[lichess]\napi_token = "YOUR_TOKEN"\n\n'
            "# Or set LICHESS_API_TOKEN in the server environment",
            language="toml",
        )
        st.caption(
            "Create a token at lichess.org/account/oauth/token/create. "
            "Keep `.streamlit/secrets.toml` out of source control. For "
            "per-account tokens, use `[lichess.tokens]` with the ChessMentor "
            "username as the key or `LICHESS_API_TOKEN_<USERNAME>`."
        )
        if not token:
            st.info("Add the token configuration, then connect here.")
        if st.button(
            "Connect or refresh Lichess account",
            disabled=not bool(token),
            key=_state_key("connect_lichess", username),
        ):
            try:
                save_lichess_connection(
                    username,
                    validate_token(token),
                    token=token,
                )
                st.success("Lichess account connected and puzzle rating refreshed.")
                st.rerun()
            except LichessApiError as error:
                st.error(str(error))
    return get_lichess_connection(username)


def _finish_puzzle(username, current, connection, token, *, solved,
                   revisit=False):
    puzzle_id = current["puzzle"]["puzzle_id"]
    newly_finalized = finalize_puzzle_attempt(
        username,
        puzzle_id,
        solved,
        replace_existing=revisit,
    )
    current["finalized"] = True
    if not newly_finalized:
        return
    if (
        revisit
        or not connection
        or not connection["rating_updates_enabled"]
        or not token
    ):
        return

    set_lichess_submission_result(username, puzzle_id, status="pending")
    try:
        update = submit_puzzle_result(token, puzzle_id, solved, rated=True)
    except LichessApiError as error:
        set_lichess_submission_result(
            username,
            puzzle_id,
            status="failed",
            error=str(error),
        )
        current["rating_feedback"] = str(error)
        return

    rating_diff = update["rating_diff"]
    rating_after = update["rating"]
    try:
        account = validate_token(token)
        save_lichess_connection(username, account, token=token)
        rating_after = account["puzzle_rating"]
    except LichessApiError as error:
        current["rating_feedback"] = (
            "Result submitted; could not refresh the displayed rating: "
            + str(error)
        )
    set_lichess_submission_result(
        username,
        puzzle_id,
        status="submitted",
        rating_diff=rating_diff,
        rating_after=rating_after,
    )
    if current.get("rating_feedback") is None:
        current["rating_feedback"] = {
            "rating_diff": rating_diff,
            "rating_after": rating_after,
        }


def _activate_puzzle(username, puzzle, *, revisit=False):
    attempt = PuzzleAttempt.start(puzzle)
    st.session_state[_state_key("active_puzzle", username)] = {
        "puzzle": puzzle,
        "attempt": attempt,
        "started": time.monotonic(),
        "feedback": None,
        "revealed": False,
        "finalized": False,
        "revisit": revisit,
        "rating_feedback": None,
    }
    st.session_state[_state_key("puzzle_session_running", username)] = True
    st.session_state[_state_key("puzzle_session_paused", username)] = False


def _new_puzzle(username, connection, token, session_id, target_offset,
                accepted_deviation, theme):
    state_key = _state_key("active_puzzle", username)
    current = st.session_state.get(state_key)
    if current and not current["finalized"]:
        _finish_puzzle(
            username,
            current,
            connection,
            token,
            solved=current["attempt"].completed,
            revisit=current.get("revisit", False),
        )
    try:
        puzzle = select_lichess_puzzle(
            username,
            session_id,
            token,
            connection["puzzle_rating"],
            target_offset=target_offset,
            accepted_deviation=accepted_deviation,
            theme=theme,
            max_attempts=5,
        )
        _activate_puzzle(username, puzzle)
        st.session_state.pop(_state_key("puzzle_selection_error", username), None)
    except (PuzzleSelectionError, LichessApiError, ValueError) as error:
        st.session_state[_state_key("puzzle_selection_error", username)] = str(error)


def _submit_move(username, current, connection, token, session_id):
    if current["finalized"]:
        return
    value = st.session_state.get(_state_key("puzzle_move", username), "").strip()
    if not value:
        return
    attempt = current["attempt"]
    try:
        move = attempt.board.parse_san(value)
    except ValueError:
        try:
            move = chess.Move.from_uci(value)
        except ValueError:
            move = None
    uci = move.uci() if move else value
    feedback = attempt.submit(uci)
    current["feedback"] = feedback
    record_puzzle_attempt(
        username,
        session_id,
        attempt.puzzle_id,
        feedback["correct"],
        elapsed_ms(current["started"]),
    )
    current["started"] = time.monotonic()
    st.session_state[_state_key("puzzle_move", username)] = ""
    if attempt.completed:
        _finish_puzzle(
            username,
            current,
            connection,
            token,
            solved=True,
            revisit=current.get("revisit", False),
        )


def _active_puzzle_view(username, connection, token, session_id,
                        target_offset, accepted_deviation, theme):
    state_key = _state_key("active_puzzle", username)
    running_key = _state_key("puzzle_session_running", username)
    paused_key = _state_key("puzzle_session_paused", username)
    current = st.session_state.get(state_key)
    running = st.session_state.get(running_key, False)
    paused = st.session_state.get(paused_key, False)

    start_column, pause_column, stop_column, next_column = st.columns(4)
    with start_column:
        if st.button(
            "Start session" if not running else "Session active",
            disabled=running or connection is None or not token,
            key=_state_key("start_puzzle_session", username),
        ):
            _new_puzzle(
                username, connection, token, session_id,
                target_offset, accepted_deviation, theme,
            )
            running = True
            current = st.session_state.get(state_key)
    with pause_column:
        if running and st.button(
            "Resume session" if paused else "Pause session",
            key=_state_key("pause_puzzle_session", username),
        ):
            st.session_state[paused_key] = not paused
            paused = not paused
    with stop_column:
        if running and st.button(
            "Stop session",
            key=_state_key("stop_puzzle_session", username),
        ):
            if current and not current["finalized"]:
                _finish_puzzle(
                    username,
                    current,
                    connection,
                    token,
                    solved=current["attempt"].completed,
                    revisit=current.get("revisit", False),
                )
            st.session_state[running_key] = False
            st.session_state[paused_key] = False
            st.session_state[state_key] = None
            current = None
            running = False
    with next_column:
        if running and st.button(
            "Next puzzle",
            key=_state_key("next_live_puzzle", username),
        ):
            _new_puzzle(
                username, connection, token, session_id,
                target_offset, accepted_deviation, theme,
            )
            current = st.session_state.get(state_key)

    selection_error = st.session_state.get(
        _state_key("puzzle_selection_error", username)
    )
    if selection_error:
        st.warning(selection_error)
    if current is None:
        if not connection:
            st.info("Connect a Lichess account to start a puzzle session.")
        elif not running:
            st.info("Start a session when you are ready for a puzzle.")
        return

    puzzle = current["puzzle"]
    attempt = current["attempt"]
    left, right = st.columns([1, 1])
    with left:
        _render_board(attempt.board)
    with right:
        st.metric("Puzzle rating", puzzle["rating"])
        requested = connection["puzzle_rating"] + target_offset
        st.caption(
            f"Difficulty range · "
            f"{max(0, requested - accepted_deviation)}–"
            f"{requested + accepted_deviation}"
        )
        st.caption(f"Themes · {puzzle['themes'] or 'not supplied'}")
        st.caption(f"Lichess puzzle rating · {connection['puzzle_rating']}")
        if current["feedback"] is None:
            result_label = "In progress"
        elif current["feedback"]["correct"]:
            result_label = "Solved" if attempt.completed else "Correct move"
        else:
            result_label = "Try again"
        st.caption(f"Current result · {result_label}")
        if paused:
            st.info("Session paused.")
        if current["feedback"]:
            if current["feedback"]["correct"]:
                st.success(
                    "Correct move."
                    + (
                        " Puzzle complete."
                        if current["feedback"]["complete"]
                        else " The opponent reply was played."
                    )
                )
            else:
                st.error("That is not the documented solution move. Try again.")
        if current.get("rating_feedback"):
            feedback = current["rating_feedback"]
            if isinstance(feedback, dict):
                st.success(
                    f"Lichess rating update: {feedback['rating_diff']:+} · "
                    f"new rating {feedback['rating_after']}"
                )
            else:
                st.warning(feedback)
        if not attempt.completed and not current["finalized"]:
            st.text_input(
                "Your move (SAN or UCI)",
                key=_state_key("puzzle_move", username),
                on_change=_submit_move,
                args=(username, current, connection, token, session_id),
                placeholder="e.g. Nxf7 or g5f7",
                disabled=paused,
            )
        if current["finalized"] and not attempt.completed:
            st.caption("This puzzle was recorded as not solved.")
        if st.button(
            "Unmark puzzle" if puzzle_was_marked(username, puzzle["puzzle_id"])
            else "Mark puzzle",
            key=_state_key(f"mark_puzzle:{puzzle['puzzle_id']}", username),
        ):
            set_puzzle_marked(
                username,
                puzzle["puzzle_id"],
                not puzzle_was_marked(username, puzzle["puzzle_id"]),
            )
            st.rerun()
        if current["feedback"] and not current["feedback"]["correct"]:
            if st.button(
                "Reveal solution",
                key=_state_key(f"reveal_puzzle:{puzzle['puzzle_id']}", username),
            ):
                current["revealed"] = True
        if current["revealed"]:
            st.warning("Solution (shown on request): " + " ".join(attempt.solution_uci()))
        if puzzle.get("game_url"):
            st.markdown(f"[Open source game]({puzzle['game_url']})")


def puzzle_was_marked(username, puzzle_id):
    puzzle = get_puzzle_history_entry(username, puzzle_id)
    return bool(puzzle and puzzle["marked"])


def _marked_puzzles_view(username):
    marked = get_marked_puzzles(username)
    if not marked:
        st.info("No marked puzzles yet.")
        return
    for start in range(0, len(marked), 3):
        columns = st.columns(3)
        for column, puzzle in zip(columns, marked[start:start + 3]):
            with column:
                with st.container(border=True):
                    st.markdown(f"### Puzzle {puzzle['puzzle_id']}")
                    st.caption(
                        f"Rating {puzzle['rating']} · "
                        f"{puzzle['themes'] or 'No themes'}"
                    )
                    st.caption(f"Marked from session · {puzzle['displayed_at']}")
                    st.markdown("**Puzzle Analysis — Coming Soon**")
                    st.button(
                        "Analyze puzzle",
                        disabled=True,
                        key=f"puzzle_analysis_placeholder:{username.casefold()}:{puzzle['puzzle_id']}",
                        use_container_width=True,
                    )
                    revisit_column, unmark_column = st.columns(2)
                    if revisit_column.button(
                        "Revisit",
                        key=f"revisit_marked_puzzle:{username.casefold()}:{puzzle['puzzle_id']}",
                        use_container_width=True,
                    ):
                        record_puzzle_revisit(username, puzzle["puzzle_id"])
                        _activate_puzzle(username, puzzle, revisit=True)
                        st.rerun()
                    if unmark_column.button(
                        "Unmark",
                        key=f"unmark_puzzle:{username.casefold()}:{puzzle['puzzle_id']}",
                        use_container_width=True,
                    ):
                        set_puzzle_marked(username, puzzle["puzzle_id"], False)
                        st.rerun()


def _history_view(username):
    history = get_puzzle_history(username)
    if not history:
        st.info("Your displayed puzzle history will appear here.")
        return
    for item in history:
        result = (
            "not attempted"
            if item["attempt_result"] is None
            else "solved" if item["attempt_result"] else "not solved"
        )
        st.caption(
            f"{item['displayed_at']} · {item['puzzle_id']} · "
            f"rating {item['rating']} · {result}"
            + (" · marked" if item["marked"] else "")
        )


def show_puzzle_training():
    st.title("Puzzle Training")
    st.caption(
        "Fetch one fresh puzzle from Lichess when you are ready. Displayed "
        "puzzles are saved locally and will not be served again in training."
    )
    username = _account_scope()
    token = _token(username)
    connection = _connect_panel(username, token)

    if connection:
        st.metric(
            f"{connection['lichess_username']} · Lichess puzzle rating",
            connection["puzzle_rating"],
        )
        current_consent = bool(connection["rating_updates_enabled"])
        enabled = st.checkbox(
            "Update my Lichess puzzle rating",
            value=current_consent,
            disabled=not bool(token),
            key=_state_key("lichess_rating_updates", username),
            help=(
                "When enabled, completed results are submitted as rated "
                "attempts. The configured token must include puzzle:write."
            ),
        )
        if enabled != current_consent:
            set_lichess_rating_updates(username, enabled)
            connection = get_lichess_connection(username)

        preferences = get_puzzle_rating_preferences(username)
        controls_left, controls_right = st.columns(2)
        with controls_left:
            target_offset = st.slider(
                "Target offset from your Lichess puzzle rating",
                min_value=-1000,
                max_value=1000,
                step=25,
                value=preferences["target_offset"],
                key=_state_key("puzzle_target_offset", username),
            )
        with controls_right:
            accepted_deviation = st.slider(
                "Accepted puzzle rating deviation",
                min_value=25,
                max_value=500,
                step=25,
                value=preferences["accepted_deviation"],
                key=_state_key("puzzle_rating_deviation", username),
            )
        if (
            target_offset != preferences["target_offset"]
            or accepted_deviation != preferences["accepted_deviation"]
        ):
            save_puzzle_rating_preferences(
                username,
                target_offset=target_offset,
                accepted_deviation=accepted_deviation,
            )
        target_rating = connection["puzzle_rating"] + target_offset
        st.caption(
            f"Requested range: {max(0, target_rating - accepted_deviation)}–"
            f"{target_rating + accepted_deviation}. Lichess difficulty is chosen "
            "from its five supported categories; puzzles outside this numerical "
            "range are discarded with a bounded retry."
        )
        themes = ["mix", *list_puzzle_themes()]
        theme = st.selectbox(
            "Puzzle theme",
            list(dict.fromkeys(themes)),
            format_func=lambda value: "Mixed puzzles" if value == "mix" else value,
            key=_state_key("live_puzzle_theme", username),
        )
    else:
        target_offset = 0
        accepted_deviation = 100
        theme = "mix"

    tabs = st.tabs(["Training", "Marked Puzzles", "History"])
    with tabs[0]:
        if connection:
            target_rating = connection["puzzle_rating"] + target_offset
            st.metric("Requested target rating", target_rating)
            _active_puzzle_view(
                username,
                connection,
                token,
                _session_id(username),
                target_offset,
                accepted_deviation,
                theme,
            )
        else:
            st.info("Connect your Lichess account to fetch puzzles.")
    with tabs[1]:
        _marked_puzzles_view(username)
    with tabs[2]:
        progress = get_puzzle_progress(username)
        first, second, third = st.columns(3)
        first.metric("Answers attempted", progress["attempts"])
        second.metric("Accuracy", f"{progress['accuracy']:.0%}")
        third.metric("Separate sessions", progress["sessions"])
        st.caption(
            f"{progress['incorrect']} incorrect answers · "
            + (
                f"{progress['avg_response_ms'] / 1000:.1f}s average response"
                if progress["avg_response_ms"] is not None
                else "No response-time history yet"
            )
        )
        with st.expander("Recent attempts"):
            for item in get_puzzle_attempt_history(username):
                st.caption(
                    f"{item['attempted_at']} · {item['puzzle_id']} · "
                    f"{'correct' if item['correct'] else 'incorrect'} · "
                    f"{item['response_ms'] / 1000:.1f}s"
                )
        with st.expander("Difficulty adjustments"):
            for item in get_puzzle_difficulty_history(username):
                st.caption(
                    f"{item['updated_at']} · {item['old_rating']} → "
                    f"{item['new_rating']} · {item['reason']}"
                )