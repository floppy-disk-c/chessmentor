import streamlit as st

from config import APP_NAME
from core.chess_com import restore_active_account
from database.db import init_database
from ui.dashboard import show_dashboard
from ui.game_review import show_game_review
from ui.mistake_library import show_mistake_library
from ui.my_games import show_my_games, show_statistics
from ui.navigation import consume_pending_navigation
from ui.opening_academy import show_opening_academy
from ui.puzzle_training import show_puzzle_training
from ui.progress import show_progress
from ui.settings import show_settings
from ui.theme import apply_theme


st.set_page_config(
    page_title=APP_NAME,
    page_icon="♟",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_database()
restore_active_account(st.session_state)

apply_theme()

st.sidebar.title("♟ ChessMentor")
st.sidebar.caption("CHESS TRAINING, MADE PERSONAL")
st.sidebar.divider()

pages = [
    "⌂ Dashboard",
    "♟ Recent Games",
    "▣ Game Review",
    "⚔ Play",
    "▥ Statistics",
    "↗ Progress",
    "♙ Training",
    "♜ Opening Academy",
    "⚔ Puzzle Training",
    "⚙ Settings",
]

consume_pending_navigation(st.session_state, pages)

page = st.sidebar.radio(
    "Navigation",
    pages,
    label_visibility="collapsed",
    key="sidebar_navigation",
)

st.sidebar.divider()
st.sidebar.caption("CHESSMENTOR  ·  PLAY, STUDY, IMPROVE")

if page == "⌂ Dashboard":
    show_dashboard()
elif page == "♟ Recent Games":
    show_my_games()
elif page == "⚔ Play":
    st.title("Play chess")
    st.markdown("Play a game on Chess.com, then import it here for a review.")
    st.link_button("Open Chess.com", "https://www.chess.com/play/online")
elif page == "▣ Game Review":
    show_game_review()
elif page == "▥ Statistics":
    show_statistics()
elif page == "↗ Progress":
    show_progress()
elif page == "♙ Training":
    show_mistake_library()
elif page == "♜ Opening Academy":
    show_opening_academy()
elif page == "⚔ Puzzle Training":
    show_puzzle_training()
elif page == "⚙ Settings":
    show_settings()
