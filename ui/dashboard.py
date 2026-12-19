import streamlit as st
from database.db import get_game_count


def show_dashboard():
    st.title("♟ ChessMentor")
    st.subheader("Your Personal Chess Improvement Assistant")

    st.markdown(
        "Welcome! ChessMentor helps you understand your mistakes, "
        "improve your chess and become a stronger player."
    )

    st.divider()

    total_games = get_game_count()

    col1, col2, col3, col4 = st.columns(4)

    col1.metric("Games Imported", total_games)
    col2.metric("Games Analysed", 0)
    col3.metric("Mistakes Identified", 0)
    col4.metric("Positions to Review", 0)

    st.divider()

    st.subheader("Your Chess Improvement Journey")

    st.info(
        "Your chess improvement dashboard is ready. "
        "Import your Chess.com games to begin."
    )

    st.markdown("### Upcoming Features")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**♟ Game Analysis**")
        st.write("Understand your mistakes using Stockfish.")

        st.markdown("**🧠 AI Explanations**")
        st.write("Learn why your moves were good or bad.")

    with col2:
        st.markdown("**📚 Mistake Library**")
        st.write("Practise positions from your previous games.")

        st.markdown("**📈 Progress Tracking**")
        st.write("Identify recurring weaknesses and track improvement.")
