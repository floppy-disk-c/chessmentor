import streamlit as st

from core.chess_com import (
    activate_account,
    get_active_username,
    restore_active_account,
)
from core.game_import import import_recent_games, import_status_message
from database.db import get_game_by_id, save_game_review

REMEMBER_ME_WIDGET_KEY = "remember_chess_com_account_input"


def _preserve_active_review(session_state):
    username = get_active_username(session_state)
    game_id = session_state.get("analysed_game")
    analyzed_username = session_state.get("analysed_game_username", "")
    lessons = session_state.get("game_lessons")
    if (
        not username
        or not game_id
        or analyzed_username.casefold() != username.casefold()
        or not isinstance(lessons, list)
    ):
        return

    game = get_game_by_id(game_id, username)
    if game is None:
        return
    save_game_review(
        username,
        game["chess_com_game_id"],
        lessons,
        rating=session_state.get("analysis_rating"),
    )


def show_settings():
    st.title("Settings")
    st.caption("Chess.com account")

    session_state = st.session_state
    active_username = restore_active_account(session_state)
    if active_username:
        st.markdown(f"Currently active account: **{active_username}**")
    else:
        st.info("No Chess.com account is active.")

    if "account_username_input" not in session_state:
        session_state["account_username_input"] = active_username
    if REMEMBER_ME_WIDGET_KEY not in session_state:
        session_state[REMEMBER_ME_WIDGET_KEY] = bool(
            session_state.get("remember_chess_com_account", False)
        )

    if active_username and not session_state.get("editing_chess_com_account"):
        if st.button("Change account", key="change_chess_com_account"):
            session_state["account_username_input"] = active_username
            session_state["editing_chess_com_account"] = True
            st.rerun()
        st.caption(
            "Your imported games and reviews stay in this workspace's database."
        )
        return

    username = st.text_input(
        "Chess.com username",
        key="account_username_input",
    )
    st.checkbox(
        "Remember me",
        key=REMEMBER_ME_WIDGET_KEY,
    )
    if not st.button("Save Account", key="save_chess_com_account"):
        return

    username = username.strip()
    if not username:
        st.error("Enter a Chess.com username before saving.")
        return

    _preserve_active_review(session_state)
    remember_me = bool(session_state[REMEMBER_ME_WIDGET_KEY])
    active_username = activate_account(
        session_state,
        username,
        remember_me=remember_me,
    )
    session_state["editing_chess_com_account"] = False

    try:
        result = import_recent_games(get_active_username(session_state))
        st.success(import_status_message(result))
    except Exception as error:
        st.error(f"Account saved, but games could not be fetched: {error}")
    st.rerun()
