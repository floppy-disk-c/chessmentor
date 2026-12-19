import streamlit as st

from config import APP_NAME
from database.db import init_database
from ui.dashboard import show_dashboard
from ui.game_review import show_game_review
from ui.mistake_library import show_mistake_library
from ui.progress import show_progress

st.set_page_config(
    page_title=APP_NAME,
    page_icon="♟",
    layout="wide",
    initial_sidebar_state="expanded"
)

init_database()

st.markdown("""
<style>
.stApp {
    background-color: #171A1C;
    color: #FFFFFF;
}

[data-testid="stSidebar"] {
    background-color: #202426;
    border-right: 1px solid #343A3D;
}

[data-testid="stMetric"] {
    background-color: #262D30;
    padding: 22px;
    border-radius: 8px;
    border: 1px solid #343A3D;
}

[data-testid="stMetricValue"] {
    color: #81B64C;
}

.stButton > button {
    background-color: #81B64C;
    color: #FFFFFF;
    border: none;
    border-radius: 5px;
    padding: 10px 18px;
    font-weight: 600;
    transition: 0.2s;
}

.stButton > button:hover {
    background-color: #A3D160;
    color: #171A1C;
    border: none;
}

h1, h2, h3 {
    color: #FFFFFF;
}

hr {
    border-color: #343A3D;
}
</style>
""", unsafe_allow_html=True)

st.sidebar.title("♟ ChessMentor")
st.sidebar.caption("YOUR PERSONAL CHESS COACH")
st.sidebar.divider()

page = st.sidebar.radio(
    "NAVIGATION",
    ["Dashboard", "Game Review", "Mistake Library", "Progress"],
    label_visibility="collapsed"
)

if page == "Dashboard":
    show_dashboard()
elif page == "Game Review":
    show_game_review()
elif page == "Mistake Library":
    show_mistake_library()
elif page == "Progress":
    show_progress()

st.sidebar.divider()
st.sidebar.caption("CHESSMENTOR v0.1")