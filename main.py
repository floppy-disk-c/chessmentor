import streamlit as st

from config import APP_NAME
from core.chess_com import restore_active_account
from database.db import init_database
from ui.game_review import show_game_review
from ui.mistake_library import show_mistake_library
from ui.my_games import show_my_games, show_statistics
from ui.opening_academy import show_opening_academy
from ui.puzzle_training import show_puzzle_training
from ui.progress import show_progress
from ui.settings import show_settings


st.set_page_config(
    page_title=APP_NAME,
    page_icon="♟",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_database()
restore_active_account(st.session_state)

st.markdown(
    """
    <style>
    :root {
        --ink: #edf2ec;
        --muted: #9da99e;
        --green: #81b64c;
        --green-bright: #a4d05d;
        --panel: rgba(22, 27, 24, .88);
        --line: rgba(218, 228, 213, .11);
    }

    .stApp {
        color: var(--ink);
        background:
            linear-gradient(110deg, rgba(14, 18, 16, .91), rgba(20, 24, 21, .86)),
            repeating-linear-gradient(2deg, #34251d 0 3px, #3e2d22 4px 8px, #30221a 9px 13px);
        background-attachment: fixed;
    }

    [data-testid="stAppViewContainer"] {
        background:
            radial-gradient(ellipse at 82% 4%, rgba(116, 78, 47, .16), transparent 44%),
            repeating-linear-gradient(88deg, transparent 0 112px, rgba(255,255,255,.012) 113px, transparent 116px);
    }

    [data-testid="stSidebar"] {
        background: rgba(17, 21, 19, .96);
        border-right: 1px solid var(--line);
    }

    [data-testid="stSidebar"] > div:first-child {
        padding-top: 1.25rem;
    }

    [data-testid="stSidebar"] h1 {
        color: var(--ink);
        font-size: 1.35rem;
        letter-spacing: -.03em;
        margin-bottom: .15rem;
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] label {
        border-radius: 9px;
        padding: .48rem .7rem;
        transition: background .18s ease, color .18s ease;
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {
        background: rgba(255,255,255,.055);
    }

    [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
        background: rgba(129, 182, 76, .17);
        color: #b6e274;
        font-weight: 650;
    }

    [data-testid="stHeader"] {
        background: rgba(17, 21, 19, .25);
    }

    [data-testid="stMetric"],
    [data-testid="stVerticalBlockBorderWrapper"] > div {
        background: var(--panel);
        border: 1px solid var(--line);
        border-radius: 13px;
        box-shadow: 0 10px 28px rgba(0,0,0,.13);
    }

    [data-testid="stMetric"] {
        padding: 1rem 1.1rem;
    }

    [data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] {
        color: var(--muted);
    }

    [data-testid="stMetricValue"] {
        color: var(--green-bright);
        font-weight: 700;
    }

    h1, h2, h3, h4 {
        color: var(--ink);
        letter-spacing: -.025em;
    }

    p, li, label {
        color: #d3dbd1;
    }

    [data-testid="stMarkdownContainer"] a {
        color: var(--green-bright);
    }

    .stButton > button, .stLinkButton > a {
        min-height: 2.45rem;
        color: #f5f8f2;
        background: #527d35;
        border: 1px solid rgba(164, 208, 93, .26);
        border-radius: 9px;
        font-weight: 650;
        transition: background .18s ease, transform .18s ease, box-shadow .18s ease;
    }

    .stButton > button:hover, .stLinkButton > a:hover {
        color: #fff;
        background: #679742;
        border-color: #a4d05d;
        box-shadow: 0 5px 16px rgba(91, 137, 55, .25);
        transform: translateY(-1px);
    }

    .stButton > button[kind="primary"] {
        color: #e8f4dc;
        background: rgba(129, 182, 76, .14);
        border: 0;
        border-radius: 0;
        box-shadow: inset 0 -2px 0 var(--green);
    }

    [data-testid="stTextInput"] input,
    [data-testid="stSelectbox"] [data-baseweb="select"] > div {
        color: var(--ink);
        background: rgba(10, 14, 12, .68);
        border-color: var(--line);
        border-radius: 9px;
    }

    hr {
        border-color: var(--line);
    }

    @media (max-width: 760px) {
        [data-testid="stMainBlockContainer"] {
            padding-left: 1rem;
            padding-right: 1rem;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.sidebar.title("♟ ChessMentor")
st.sidebar.caption("YOUR PERSONAL CHESS COACH")
st.sidebar.divider()

pages = [
    "▤  My Games",
    "▣  Game Review",
    "⚔️  Play",
    "▥  Statistics",
    "📈  Progress",
    "♙  Training",
    "♜  Opening Academy",
    "⚔  Puzzle Training",
    "⚙  Settings",
]

if st.session_state.get("sidebar_navigation") not in pages:
    st.session_state["sidebar_navigation"] = pages[0]

page = st.sidebar.radio(
    "Navigation",
    pages,
    label_visibility="collapsed",
    key="sidebar_navigation",
)

st.sidebar.divider()
st.sidebar.caption("CHESSMENTOR  ·  YOUR PERSONAL CHESS COACH")

if page == "▤  My Games":
    show_my_games()
elif page == "⚔️  Play":
    st.title("Play chess")
    st.markdown("Play a game on Chess.com, then import it here for a review.")
    st.link_button("Open Chess.com", "https://www.chess.com/play/online")
elif page == "▣  Game Review":
    show_game_review()
elif page == "▥  Statistics":
    show_statistics()
elif page == "📈  Progress":
    show_progress()
elif page == "♙  Training":
    show_mistake_library()
elif page == "♜  Opening Academy":
    show_opening_academy()
elif page == "⚔  Puzzle Training":
    show_puzzle_training()
elif page == "⚙  Settings":
    show_settings()
