from dataclasses import dataclass, field
import threading
import time
import uuid

import chess
import chess.svg
import streamlit as st
import streamlit.components.v1 as components

from config import DATA_DIR
from core.chess_com import get_active_username, get_current_rapid_rating
from core.puzzle_training import (
    PuzzleAttempt,
    choose_puzzle,
    download_lichess_puzzles,
    elapsed_ms,
    get_puzzle_attempt_history,
    get_puzzle_count,
    get_puzzle_difficulty_history,
    get_puzzle_preferences,
    get_puzzle_progress,
    get_puzzle_target_rating,
    import_puzzle_file,
    list_puzzle_themes,
    record_puzzle_attempt,
    save_puzzle_preferences,
)


@dataclass
class _ImportJob:
    running: bool = True
    result: dict | None = None
    error: str | None = None
    processed: int = 0
    imported: int = 0
    errors: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


def _start_import(path=None):
    job = _ImportJob()
    st.session_state["puzzle_import_job"] = job

    def run():
        try:
            source = (
                download_lichess_puzzles(
                    DATA_DIR / "lichess_db_puzzle.csv.zst"
                )
                if path is None
                else path
            )

            def progress(processed, imported, errors):
                with job.lock:
                    job.processed = processed
                    job.imported = imported
                    job.errors = errors

            job.result = import_puzzle_file(source, on_progress=progress)
        except Exception as error:
            job.error = str(error)
        finally:
            job.running = False

    threading.Thread(target=run, daemon=True).start()


def _show_import_job():
    job = st.session_state.get("puzzle_import_job")
    if job is None:
        return
    with job.lock:
        processed, imported, errors = (
            job.processed,
            job.imported,
            job.errors,
        )
    if job.running:
        st.info(
            f"Import running — {processed:,} rows processed, "
            f"{imported:,} new puzzles, {errors:,} invalid rows."
        )
        return
    if job.error:
        st.error(f"Puzzle import failed: {job.error}")
    elif job.result:
        st.success(
            f"Import {job.result['status']}: "
            f"{job.result['imported_count']:,} new puzzles, "
            f"{job.result['error_count']:,} invalid rows."
        )


@st.fragment(run_every="2s")
def _import_status_fragment():
    _show_import_job()


def _show_import_controls():
    st.subheader("Import the official Lichess puzzle database")
    st.caption(
        "The compressed CSV is streamed into local SQLite. An interrupted "
        "download or import can resume; imported PuzzleIds are deduplicated."
    )
    path = st.text_input(
        "Path to an existing .csv.zst file",
        key="puzzle_import_path",
        placeholder="C:\\path\\to\\lichess_db_puzzle.csv.zst",
    )
    left, right = st.columns(2)
    if left.button(
        "Download official database and import",
        disabled=bool(
            st.session_state.get("puzzle_import_job")
            and st.session_state["puzzle_import_job"].running
        ),
        key="download_lichess_puzzles",
    ):
        _start_import()
    if right.button(
        "Import local file",
        disabled=not path.strip() or bool(
            st.session_state.get("puzzle_import_job")
            and st.session_state["puzzle_import_job"].running
        ),
        key="import_local_puzzles",
    ):
        _start_import(path.strip())
    _import_status_fragment()


def _account_scope():
    username = get_active_username(st.session_state)
    return username or "__local__"


def _session_id(username):
    key = f"puzzle_session_id:{username.casefold()}"
    if key not in st.session_state:
        st.session_state[key] = str(uuid.uuid4())
    return st.session_state[key]


def _rating_control(username):
    key = f"puzzle_rapid_rating:{username.casefold()}"
    if key not in st.session_state:
        matched = (
            st.session_state.get("analysis_rating")
            if st.session_state.get("analysis_rating_username", "").casefold()
            == username.casefold()
            else None
        )
        st.session_state[key] = matched or 0
    sync_column, rating_column = st.columns([1, 2])
    with sync_column:
        if username and st.button("Sync Chess.com Rapid", key="sync_puzzle_rating"):
            try:
                st.session_state[key] = get_current_rapid_rating(username)
                st.success("Rapid rating synced.")
            except Exception as error:
                st.error(f"Could not sync Rapid rating: {error}")
    with rating_column:
        rating = st.number_input(
            "Current Chess.com Rapid rating",
            min_value=0,
            max_value=3000,
            step=25,
            key=key,
            help="The initial puzzle target is this rating plus 200.",
        )
    return int(rating) if rating else None


def _render_board(board):
    svg = chess.svg.board(
        board=board,
        size=480,
        coordinates=True,
        colors={
            "square light": "#d8b98b",
            "square dark": "#805b3b",
            "margin": "#262421",
        },
    )
    components.html(svg, height=500, scrolling=False)


def _new_puzzle(username, target, theme, one_move):
    state_key = f"active_puzzle:{username.casefold()}"
    current = st.session_state.get(state_key)
    puzzle = choose_puzzle(
        target,
        theme=theme,
        one_move_only=one_move,
        exclude_id=current["puzzle"]["puzzle_id"] if current else None,
    )
    if puzzle is None:
        st.warning("No matching imported puzzles. Try another theme or import more.")
        return
    st.session_state[state_key] = {
        "puzzle": puzzle,
        "attempt": PuzzleAttempt.start(puzzle),
        "started": time.monotonic(),
        "feedback": None,
        "revealed": False,
    }


def _submit_move(username, current):
    value = st.session_state.get(f"puzzle_move:{username.casefold()}", "").strip()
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
        _session_id(username),
        attempt.puzzle_id,
        feedback["correct"],
        elapsed_ms(current["started"]),
    )
    current["started"] = time.monotonic()
    st.session_state[f"puzzle_move:{username.casefold()}"] = ""


def _show_active_puzzle(username, target, theme, one_move, show_themes):
    state_key = f"active_puzzle:{username.casefold()}"
    current = st.session_state.get(state_key)
    if st.button("Next puzzle", key=f"next_puzzle:{username.casefold()}"):
        _new_puzzle(username, target, theme, one_move)
        current = st.session_state.get(state_key)
    if current is None:
        st.info("Choose a training filter, then select **Next puzzle**.")
        return

    puzzle = current["puzzle"]
    attempt = current["attempt"]
    left, right = st.columns([1, 1])
    with left:
        _render_board(attempt.board)
    with right:
        st.metric("Puzzle rating", puzzle["rating"])
        if theme:
            st.caption(f"Selected theme: {theme}")
        if show_themes:
            st.caption(f"Lichess themes: {puzzle['themes']}")
        if current["feedback"]:
            if current["feedback"]["correct"]:
                st.success(
                    "Correct move."
                    + (" Puzzle complete." if current["feedback"]["complete"] else "")
                )
            else:
                st.error("Not the documented solution move. Try again.")
        if not attempt.completed:
            st.text_input(
                "Your move (SAN or UCI)",
                key=f"puzzle_move:{username.casefold()}",
                on_change=_submit_move,
                args=(username, current),
                placeholder="e.g. Nxf7 or g5f7",
            )
        elif st.button(
            "Retry this puzzle",
            key=f"retry_puzzle:{username.casefold()}",
        ):
            st.session_state[state_key] = {
                "puzzle": puzzle,
                "attempt": PuzzleAttempt.start(puzzle),
                "started": time.monotonic(),
                "feedback": None,
                "revealed": False,
            }
            st.rerun()

        if (
            current["feedback"]
            and not current["feedback"]["correct"]
            and not current["revealed"]
            and st.button(
                "Reveal solution",
                key=f"reveal_puzzle:{username.casefold()}",
            )
        ):
            current["revealed"] = True
        if current["revealed"]:
            st.warning("Solution (shown on request): " + " ".join(attempt.solution_uci()))
        st.markdown(f"[Open source game]({puzzle['game_url']})")
        st.caption(
            "The Lichess puzzle dataset supplies moves and themes, not authored "
            "explanations. No explanation is inferred from its theme labels."
        )


def show_puzzle_training():
    st.title("Puzzle Training")
    st.caption(
        "Train offline on locally imported Lichess puzzles. Original Lichess "
        "themes and puzzle metadata are retained."
    )
    total = get_puzzle_count()
    st.metric("Validated puzzles available", f"{total:,}")
    with st.expander("Import and update puzzle database", expanded=total == 0):
        _show_import_controls()
    if total == 0:
        st.info("Import the official Lichess dataset to begin training.")
        return

    username = _account_scope()
    rapid_rating = _rating_control(username)
    themes = ["All themes", *list_puzzle_themes()]
    preferences = get_puzzle_preferences(username)
    theme_key = f"puzzle_theme_filter:{username.casefold()}"
    mode_key = f"puzzle_training_mode:{username.casefold()}"
    show_themes_key = f"show_puzzle_themes:{username.casefold()}"
    if theme_key not in st.session_state:
        st.session_state[theme_key] = (
            preferences["theme"]
            if preferences["theme"] in themes
            else "All themes"
        )
    if mode_key not in st.session_state:
        st.session_state[mode_key] = (
            "One-move puzzles"
            if preferences["one_move_only"]
            else "Full puzzle collection"
        )
    if show_themes_key not in st.session_state:
        st.session_state[show_themes_key] = bool(preferences["show_themes"])
    left, middle, right = st.columns(3)
    with left:
        theme = st.selectbox("Theme", themes, key=theme_key)
    with middle:
        mode = st.selectbox(
            "Training set",
            ["Full puzzle collection", "One-move puzzles"],
            key=mode_key,
        )
    with right:
        show_themes = st.checkbox(
            "Show original Lichess themes",
            key=show_themes_key,
        )
    selected_theme = None if theme == "All themes" else theme
    one_move = mode == "One-move puzzles"
    if (
        selected_theme != preferences["theme"]
        or int(one_move) != preferences["one_move_only"]
        or int(show_themes) != preferences["show_themes"]
    ):
        save_puzzle_preferences(
            username,
            theme=selected_theme,
            one_move_only=one_move,
            show_themes=show_themes,
        )
    if not get_puzzle_count(selected_theme, one_move_only=one_move):
        st.warning("No puzzles match this filter.")
        return
    if rapid_rating is None:
        st.info("Enter or sync your current Chess.com Rapid rating to set the initial target.")
        return
    target = get_puzzle_target_rating(username, rapid_rating)
    progress = get_puzzle_progress(username)
    a, b, c = st.columns(3)
    a.metric("Chess.com Rapid rating", rapid_rating)
    b.metric("Internal puzzle difficulty", target)
    c.metric("Answers attempted", progress["attempts"])
    st.metric("Accuracy", f"{progress['accuracy']:.0%}")
    st.caption(
        f"{progress['sessions']} separate sessions · "
        f"{progress['incorrect']} incorrect answers · "
        + (
            f"{progress['avg_response_ms'] / 1000:.1f}s average response"
            if progress["avg_response_ms"] is not None
            else "No response-time history yet"
        )
    )
    with st.expander("Training history"):
        st.markdown("**Recent attempts**")
        for item in get_puzzle_attempt_history(username):
            st.caption(
                f"{item['attempted_at']} · {item['puzzle_id']} · "
                f"{'correct' if item['correct'] else 'incorrect'} · "
                f"{item['response_ms'] / 1000:.1f}s"
            )
        st.markdown("**Difficulty adjustments**")
        for item in get_puzzle_difficulty_history(username):
            st.caption(
                f"{item['updated_at']} · {item['old_rating']} → "
                f"{item['new_rating']} · {item['reason']}"
            )
    _show_active_puzzle(
        username, target, selected_theme, one_move, show_themes
    )
