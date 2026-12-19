import streamlit as st

from core.chess_com import fetch_all_games
from database.db import save_games


def show_game_review():

    st.title("♟ Chess.com Game Importer")

    st.write(
        "Import your Chess.com games into your personal chess database."
    )

    username = st.text_input(
        "Chess.com Username",
        value="charankarthikeya2009"
    )

    if st.button("Import Rapid Games"):

        if not username.strip():
            st.error("Please enter a username.")

        else:

            try:

                with st.spinner("Fetching your Chess.com games..."):

                    games = fetch_all_games(username.strip())

                    rapid_games = [
                        game for game in games
                        if game["time_class"] == "rapid"
                    ]

                    imported, duplicates = save_games(
                        rapid_games,
                        username.strip()
                    )

                st.success("Import completed!")

                col1, col2, col3 = st.columns(3)

                col1.metric("Discovered", len(rapid_games))
                col2.metric("Imported", imported)
                col3.metric("Duplicates", duplicates)

            except Exception as error:

                st.error(f"Import failed: {error}")