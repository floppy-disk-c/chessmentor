import streamlit as st

from core.chess_com import get_active_username
from database.db import (
    get_game_count,
    get_latest_game_review,
    get_reviewed_game_ids,
)


def show_progress():
    username = get_active_username(st.session_state)
    account_key = username.casefold()
    reviewed_ids = get_reviewed_game_ids(username)
    latest_review = get_latest_game_review(username)
    lessons = latest_review["lessons"] if latest_review else []
    rating = (
        st.session_state.get("analysis_rating")
        if st.session_state.get(
            "analysis_rating_username",
            "",
        ).casefold() == account_key
        else None
    )
    if rating is None and latest_review:
        rating = latest_review["rating"]

    st.markdown("### Your improvement journey")
    st.caption("A snapshot of your training activity in this session.")

    games, reviewed, positions = st.columns(3)
    games.metric("Games in library", get_game_count(username=username))
    reviewed.metric("Games reviewed", len(reviewed_ids))
    positions.metric("Positions to revisit", len(lessons))

    st.markdown("#### Rapid rating")
    if rating is not None:
        st.metric("Latest synced rating", rating)
        st.caption(f"Coaching target · {rating + 50}")
    else:
        st.info("Review a game to sync your Rapid rating and start tracking progress.")

    st.markdown("#### Training focus")
    if lessons:
        st.write(
            f"Your latest review found **{len(lessons)} positions** "
            "to study. Revisit the recommended moves in Game Review."
        )
    else:
        st.write("Analyze an imported game to find positions worth revisiting.")
