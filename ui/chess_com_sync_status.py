import streamlit as st

from core.chess_com_sync import (
    automatic_sync_enabled,
    consume_completed_sync,
    get_account_sync_status,
    is_syncing,
    request_account_sync,
)
from database.db import get_chess_com_rapid_rating, get_game_count


@st.fragment(run_every="30s")
def show_chess_com_sync_status(username):
    if not username:
        return
    try:
        completed = consume_completed_sync(username)
    except Exception as error:
        st.error(f"Chess.com synchronization failed: {error}")
        completed = None
    if completed is not None:
        st.rerun(scope="app")

    if automatic_sync_enabled():
        request_account_sync(username)
    states = get_account_sync_status(username)
    rating = get_chess_com_rapid_rating(username)
    last_games = (states["games"] or {}).get("last_successful_sync_at")
    last_rapid = (states["rapid"] or {}).get("last_successful_sync_at")

    with st.container(border=True):
        st.markdown("#### Chess.com synchronization")
        st.caption(
            f"Current Rapid · {rating['rating'] if rating else '—'}"
            f"  ·  {get_game_count(username=username)} recent games saved"
        )
        st.caption(
            f"Rapid rating last synchronized · "
            f"{last_rapid + ' UTC' if last_rapid else 'Not synchronized'}"
        )
        st.caption(
            f"Recent games last synchronized · "
            f"{last_games + ' UTC' if last_games else 'Not synchronized'}"
        )

        errors = [
            f"{label}: {state['last_error']}"
            for label, state in (
                ("Rapid rating", states["rapid"]),
                ("Recent games", states["games"]),
            )
            if state and state["status"] == "error" and state.get("last_error")
        ]
        syncing = is_syncing(username) or any(
            state and state["status"] == "syncing"
            for state in states.values()
        )
        if syncing:
            st.caption("↻ Synchronizing in the background; cached data remains available.")
        if errors:
            st.warning(
                "Chess.com is unavailable; saved data is unchanged. "
                + " · ".join(errors)
            )
        elif not syncing:
            st.caption("Synchronization is up to date.")

        if st.button("Sync now", key=f"force_chess_com_sync:{username.casefold()}"):
            request_account_sync(username, force=True)
            st.rerun(scope="fragment")
