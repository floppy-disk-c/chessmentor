import hashlib

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from core.chess_com import (
    activate_account,
    get_active_username,
    restore_active_account,
)
from core.game_import import import_recent_games, import_status_message
from core.lichess_api import (
    LichessInvalidTokenError,
    LichessPermissionError,
    LichessApiError,
    configured_token,
    validate_token,
)
from core.puzzle_training import (
    get_lichess_connection,
    save_lichess_connection,
)
from database.db import get_game_by_id, save_game_review

REMEMBER_ME_WIDGET_KEY = "remember_chess_com_account_input"


def _lichess_connection_panel(username):
    try:
        secrets = st.secrets
    except StreamlitSecretNotFoundError:
        secrets = {}
    token = configured_token(username, secrets)
    connection = get_lichess_connection(username)
    fingerprint = hashlib.sha256(token.encode("utf-8")).hexdigest() if token else None
    validated = bool(
        token
        and connection
        and connection.get("token_fingerprint") == fingerprint
    )

    with st.container(border=True):
        st.markdown("#### Lichess connection")
        if not token:
            st.error("Missing token. Lichess is not connected.")
        elif validated:
            st.success(
                f"Token configured and validated · "
                f"Account connected: {connection['lichess_username']}."
            )
        elif connection:
            st.info(
                f"Token configured but not validated for the current token. "
                f"Previous connection: {connection['lichess_username']}."
            )
        else:
            st.info("Token configured but not validated; no account connection.")
        st.markdown(
            "Minimum permission: **puzzle:read**. Add **puzzle:write** only "
            "if you choose to submit rated puzzle results."
        )
        if token and not validated and st.button(
            "Validate token and connect account",
            key="settings_validate_lichess",
        ):
            try:
                account = validate_token(token)
                save_lichess_connection(username, account, token=token)
                st.success(
                    f"Token validated and {account['username']} connected."
                )
                st.rerun()
            except LichessInvalidTokenError as error:
                st.error(f"Invalid token: {error}")
            except LichessPermissionError as error:
                st.error(f"Missing permissions: {error}")
            except LichessApiError as error:
                st.error(f"Lichess validation failed: {error}")
        st.caption(
            "This validates a configured personal token; it is not an OAuth "
            "redirect login. Token values remain server-side."
        )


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
    st.markdown('<div class="cm-eyebrow">Workspace settings</div>', unsafe_allow_html=True)
    st.title("Settings")
    st.caption("Manage the account whose games, reviews, and training progress are shown here.")

    session_state = st.session_state
    active_username = restore_active_account(session_state)
    _lichess_connection_panel(active_username or "__local__")
    with st.container(border=True):
        st.markdown("#### Chess.com account")
        if active_username:
            st.markdown(f"**Active account · {active_username}**")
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
                "Imported games and reviews remain stored locally and are "
                "isolated by the active Chess.com username."
            )
            return

        username = st.text_input(
            "Chess.com username",
            key="account_username_input",
        )
        st.checkbox(
            "Remember me on this device",
            key=REMEMBER_ME_WIDGET_KEY,
        )
        if not st.button("Save account", key="save_chess_com_account", type="primary"):
            return

        username = username.strip()
        if not username:
            st.error("Enter a Chess.com username before saving.")
            return

        _preserve_active_review(session_state)
        remember_me = bool(session_state[REMEMBER_ME_WIDGET_KEY])
        activate_account(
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
