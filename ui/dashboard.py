import streamlit as st

from core.chess_com import get_active_username
from core.opening_academy import (
    get_opening_chapters,
    is_theory_complete,
    list_opening_studies,
    list_starter_openings,
    list_variation_lines,
    seed_starter_repertoire,
)
from core.puzzle_training import get_puzzle_progress
from database.db import (
    get_game_count,
    get_chess_com_rapid_rating,
    get_recent_games,
    get_reviewed_game_ids,
)
from ui.navigation import queue_navigation
from ui.chess_com_sync_status import show_chess_com_sync_status


def show_dashboard():
    username = get_active_username(st.session_state)
    st.markdown('<div class="cm-eyebrow">Your chess workspace</div>', unsafe_allow_html=True)
    st.title("Dashboard")
    st.caption("A quick view of your games and the next useful step in your training.")
    if not username:
        st.info("Set your Chess.com account in Settings to build your personal dashboard.")
        st.button(
            "Open Settings",
            key="dashboard_settings",
            on_click=queue_navigation,
            args=(st.session_state, "⚙ Settings"),
        )
        return

    show_chess_com_sync_status(username)
    games = get_recent_games(limit=5, username=username, include_pgn=False)
    reviewed = get_reviewed_game_ids(username)
    puzzle_progress = get_puzzle_progress(username)
    seed_starter_repertoire(username)
    openings = list_starter_openings(username)
    rapid_rating = get_chess_com_rapid_rating(username)
    starter_ids = {opening["study_id"] for opening in openings}
    total_lines = completed_lines = 0
    for study in list_opening_studies():
        if study["study_id"] not in starter_ids:
            continue
        for chapter in get_opening_chapters(study["study_id"]):
            for line in list_variation_lines(chapter["pgn"]):
                total_lines += 1
                completed_lines += is_theory_complete(
                    username,
                    study["study_id"],
                    chapter["chapter_id"],
                    line["variation_key"],
                )
    opening_progress = completed_lines / total_lines if total_lines else 0

    first, second, third, fourth, fifth = st.columns(5)
    first.metric(
        "Chess.com Rapid",
        rapid_rating["rating"] if rapid_rating else "—",
    )
    second.metric("Games in library", get_game_count(username=username))
    third.metric("Games reviewed", len(reviewed))
    fourth.metric("Puzzle accuracy", f"{puzzle_progress['accuracy']:.0%}")
    fifth.metric("Opening theory", f"{opening_progress:.0%}")

    st.markdown("### Pick up where you left off")
    col_games, col_training = st.columns([1.35, 1], gap="large")
    with col_games:
        with st.container(border=True):
            st.markdown("#### Recent games")
            if not games:
                st.caption("Games appear here after you import or refresh your library.")
            for game in games:
                st.markdown(
                    f"**{game['white_player']}** vs **{game['black_player']}**"
                    f"  ·  {game['result']}  ·  {game['played_at'] or 'Date unavailable'}"
                )
            st.button(
                "Browse Recent Games",
                key="dashboard_games",
                use_container_width=True,
                on_click=queue_navigation,
                args=(st.session_state, "♟ Recent Games"),
            )
    with col_training:
        with st.container(border=True):
            st.markdown("#### Suggested next activity")
            if puzzle_progress["attempts"] == 0:
                suggestion = "Start a puzzle session to sharpen calculation."
                destination = "⚔ Puzzle Training"
            elif openings:
                suggestion = f"Continue your {openings[0]['opening_name']} repertoire."
                destination = "♜ Opening Academy"
            else:
                suggestion = "Review a recent game and identify one position to revisit."
                destination = "▣ Game Review"
            st.write(suggestion)
            st.caption(
                f"{puzzle_progress['attempts']} puzzle answers recorded · "
                f"{len(openings)} starter openings enabled"
            )
            st.button(
                "Continue Training",
                type="primary",
                key="dashboard_continue",
                use_container_width=True,
                on_click=queue_navigation,
                args=(st.session_state, destination),
            )
