import streamlit as st

from database.db import get_game_count


def show_progress():
    reviewed_ids = st.session_state.get("reviewed_game_ids", set())
    lessons = st.session_state.get("game_lessons", [])
    rating = st.session_state.get("analysis_rating")

    st.markdown("### Your improvement journey")
    st.caption("A snapshot of your training activity in this session.")

    games, reviewed, positions = st.columns(3)
    games.metric("Games in library", get_game_count())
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
