import streamlit as st
import chess
import chess.svg
import streamlit.components.v1 as components

from core.chess_com import (
    fetch_all_games,
    get_current_rapid_rating
)

from core.game_coach import coach_game

from database.db import (
    save_games,
    get_recent_games
)


def _format_score(score, player):
    if score["type"] == "mate":
        mate_in = score["value"]
        if mate_in is None:
            return f"Forced mate for {player}; distance unavailable"
        if mate_in > 0:
            return f"Forced mate in {mate_in} for {player}"
        if mate_in < 0:
            return f"Forced mate in {abs(mate_in)} against {player}"
        return f"{player} is checkmated"

    return f"{score['value'] / 100:+.2f} pawns for {player}"


def show_game_review():

    st.title("♟ Game Review")
    st.caption("YOUR PERSONAL CHESS COACH")

    # =====================================
    # SECTION 1: IMPORT GAMES
    # =====================================

    st.subheader("Import Chess.com Games")

    st.session_state.setdefault("review_username", "charankarthikeya2009")
    username = st.text_input(
        "Chess.com Username",
        key="review_username"
    )

    if st.button("Import Rapid Games", use_container_width=True):

        if not username.strip():
            st.error("Please enter a username.")

        else:
            try:
                with st.spinner("Fetching your games..."):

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

    st.divider()

    # =====================================
    # SECTION 2: SELECT A GAME
    # =====================================

    st.subheader("Review Your Games")

    games = get_recent_games(limit=50)

    if not games:
        st.info("No games found. Import your games first.")
        return

    game_options = {}

    for game in games:

        white = game[2]
        black = game[3]
        result = game[4]
        played_at = game[6]

        label = (
            f"{white} vs {black} | "
            f"{result} | {played_at} | #{game[0]}"
        )

        game_options[label] = game

    requested_game_id = st.session_state.get("review_game_id")
    selected_index = next(
        (
            index
            for index, game in enumerate(game_options.values())
            if game["id"] == requested_game_id
        ),
        0,
    )
    selected_label = st.selectbox(
        "Select a game",
        list(game_options.keys()),
        index=selected_index,
        key="review_game_select",
    )

    selected_game = game_options[selected_label]
    st.session_state["review_game_id"] = selected_game["id"]

    game_username = str(selected_game["username"] or username).strip()
    username_lower = game_username.lower()

    white_player = str(selected_game["white_player"]).lower()
    black_player = str(selected_game["black_player"]).lower()

    if white_player == username_lower:
        player_color = "White"

    elif black_player == username_lower:
        player_color = "Black"

    else:
        st.error(
            "The saved account username does not match either player in "
            "this game. Update the account username and import the game again."
        )
        return

    st.write(f"**Your colour:** {player_color} · **Account:** {game_username}")

    # =====================================
    # SECTION 3: ANALYSE GAME
    # =====================================

    if st.button("Analyse This Game", use_container_width=True):

        try:
            current_rating = get_current_rapid_rating(
                game_username
            )

            target_rating = current_rating + 50

            pgn_text = selected_game["pgn"]

            with st.spinner(
                "Stockfish is analysing your game. This may take a while..."
            ):

                lessons = coach_game(
                    pgn_text,
                    target_rating=target_rating,
                    player_color=player_color,
                    depth=12
                )

            st.session_state["game_lessons"] = lessons
            st.session_state["analysed_game"] = selected_game["id"]
            st.session_state["analysis_rating"] = current_rating
            reviewed_ids = set(st.session_state.get("reviewed_game_ids", set()))
            reviewed_ids.add(selected_game["id"])
            st.session_state["reviewed_game_ids"] = reviewed_ids

        except Exception as error:
            st.error(f"Analysis failed: {error}")

    # =====================================
    # SECTION 4: DISPLAY RESULTS
    # =====================================

    if st.session_state.get("analysed_game") == selected_game["id"]:

        lessons = st.session_state.get("game_lessons", [])

        rating = st.session_state.get("analysis_rating")

        st.divider()
        st.subheader("Analysis Results")

        st.metric("Your Rapid Rating", rating)
        st.metric("Coaching Target", rating + 50)

        if not lessons:

            st.success(
                "No significant mistakes were detected in this game."
            )

        else:

            st.write(
                f"**{len(lessons)} positions need attention.**"
            )

            for index, lesson in enumerate(lessons, start=1):

                with st.expander(
                    f"{lesson['classification']} — "
                    f"Move {lesson['move_number']}: "
                    f"{lesson['played_move']}"
                ):

                    # Reconstruct the position before your move
                    board = chess.Board(lesson["fen"])

                    # Display the chessboard
                    board_svg = chess.svg.board(
                        board=board,
                        size=420
                    )

                    components.html(
                        board_svg,
                        height=440,
                        scrolling=False
                    )

                    st.write(
                        f"**Your move:** {lesson['played_move']}"
                    )

                    if lesson["centipawn_loss"] is None:
                        st.write(
                            "**Centipawn loss:** Not applicable "
                            "for forced-mate evaluations"
                        )
                        st.write(
                            f"**Stockfish before:** "
                            f"{_format_score(lesson['score_before'], player_color)}"
                        )
                        st.write(
                            f"**Stockfish after:** "
                            f"{_format_score(lesson['score_after'], player_color)}"
                        )
                    else:
                        st.write(
                            f"**Centipawn loss:** "
                            f"{lesson['centipawn_loss']}"
                        )

                    st.write(
                        f"**ChessMentor recommends:** "
                        f"{lesson['recommended_move']}"
                    )

                    st.write(
                        f"**Stockfish's best move:** "
                        f"{lesson['engine_best_move']}"
                    )

                    st.markdown("### ChessMentor's Explanation")

                    st.write(lesson["explanation"])