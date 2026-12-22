import io
from html import escape

import chess
import chess.pgn
import chess.svg
import streamlit as st
import streamlit.components.v1 as components

from core.chess_com import (
    fetch_game_pgn,
    get_active_username,
    get_current_rapid_rating
)
from core.game_coach import (
    analyze_game_for_review,
    build_game_lessons,
)
from core.game_import import (
    import_recent_games,
    import_status_message,
    load_more_games,
)
from core.llm_explainer import (
    generate_game_response,
    get_llm_provider,
    is_llm_enabled,
)
from core.review_packet import (
    build_review_packet,
    save_review_packet,
)
from core.review_response import parse_review_response
from database.db import (
    get_game_count,
    get_game_pgn,
    get_game_review,
    get_import_progress,
    get_recent_games,
    save_game_pgn,
    save_game_review,
)


CLASSIFICATION_COLORS = {
    "Brilliant": "#1bada6",
    "Great": "#81b64c",
    "Best": "#81b64c",
    "Excellent": "#a4d05d",
    "Good": "#81b64c",
    "Inaccuracy": "#f0c15a",
    "Mistake": "#ffa459",
    "Blunder": "#ca3431",
}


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

    return f"{score['value'] / 100:+.2f}"


def _review_moves(pgn_text, lessons):
    game = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if game is None:
        raise ValueError("Could not read the selected game's PGN.")

    lessons_by_ply = {
        lesson["ply_index"]: lesson
        for lesson in lessons
        if "ply_index" in lesson
    }
    lessons_by_id = {
        lesson["move_id"]: lesson
        for lesson in lessons
        if lesson.get("move_id")
    }
    board = game.board()
    moves = []
    for ply_index, move in enumerate(game.mainline_moves(), start=1):
        move_id = f"M{ply_index:03d}"
        lesson = lessons_by_id.get(
            move_id,
            lessons_by_ply.get(ply_index),
        )
        moves.append({
            "move_id": move_id,
            "ply_index": ply_index,
            "move_number": board.fullmove_number,
            "color": "White" if board.turn == chess.WHITE else "Black",
            "san": board.san(move),
            "fen": board.fen(),
            "from_square": chess.square_name(move.from_square),
            "to_square": chess.square_name(move.to_square),
            "lesson": lesson,
        })
        board.push(move)
    return moves


def _render_board(move=None):
    board = chess.Board(move["fen"]) if move else chess.Board()
    squares = []
    arrows = []

    if move:
        source = chess.parse_square(move["from_square"])
        target = chess.parse_square(move["to_square"])
        squares = [source, target]
        lesson = move["lesson"]
        recommended_move = (
            lesson.get("recommended_move")
            if lesson
            else None
        )
        if recommended_move:
            try:
                suggested = board.parse_san(recommended_move)
                arrows = [
                    chess.svg.Arrow(
                        suggested.from_square,
                        suggested.to_square,
                        color="#81b64c",
                    )
                ]
            except ValueError:
                arrows = []

    board_svg = chess.svg.board(
        board=board,
        size=480,
        flipped=True,
        squares=squares,
        arrows=arrows,
        colors={
            "square light": "#d8b98b",
            "square dark": "#805b3b",
            "square light lastmove": "#f2ae54",
            "square dark lastmove": "#d9943f",
            "margin": "#262421",
        },
    )
    components.html(board_svg, height=500, scrolling=False)


def _classification_label(classification):
    if isinstance(classification, str):
        for label in CLASSIFICATION_COLORS:
            if classification.casefold() == label.casefold():
                return label
    return "Mistake"


def _game_player_color(game, username):
    username_lower = username.strip().casefold()
    white_player = str(game["white_player"] or "").casefold()
    black_player = str(game["black_player"] or "").casefold()
    if white_player == username_lower:
        return "White"
    if black_player == username_lower:
        return "Black"
    return None


def _render_eval_graph(lessons, total_plies, current_index=None):
    points = []
    for lesson in lessons:
        score = lesson.get("score_after", {})
        if score.get("type") == "cp" and score.get("value") is not None:
            points.append((lesson["ply_index"], score["value"] / 100))

    if not points:
        st.caption("Evaluation graph is unavailable for this game.")
        return

    values = [value for _, value in points]
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        minimum -= 0.5
        maximum += 0.5
    span = maximum - minimum
    coordinates = [
        (
            12 + 256 * (ply_index - 1) / max(total_plies - 1, 1),
            82 - 68 * (value - minimum) / span,
        )
        for ply_index, value in points
    ]
    path = " ".join(
        ("M" if index == 0 else "L") + f" {x:.1f} {y:.1f}"
        for index, (x, y) in enumerate(coordinates)
    )
    playhead = ""
    if current_index is not None:
        x = 12 + 256 * current_index / max(total_plies - 1, 1)
        playhead = (
            f'<line x1="{x:.1f}" y1="8" x2="{x:.1f}" y2="86" '
            'stroke="#f1eee8" stroke-opacity=".72" stroke-width="1.5"/>'
        )

    st.markdown(
        '<svg viewBox="0 0 280 96" role="img" aria-label="Engine evaluation '
        'at reviewed positions" style="display:block;width:100%;height:96px">'
        '<line x1="8" y1="48" x2="272" y2="48" stroke="#aaa39a" '
        'stroke-opacity=".25"/>'
        '<path d="' + path + '" fill="none" stroke="#81b64c" '
        'stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>'
        + playhead
        + "</svg>",
        unsafe_allow_html=True,
    )


def _panel_styles():
    st.markdown(
        """
        <style>
        .review-eyebrow {
            color: #a7a096; font-size: .72rem; font-weight: 750;
            letter-spacing: .12em; text-transform: uppercase;
        }
        .review-card {
            background: #262421; border: 1px solid rgba(255,255,255,.08);
            border-radius: 12px; padding: 1rem 1.1rem; margin-bottom: .65rem;
        }
        .review-callout {
            background: #fff; color: #262421; border-radius: 12px;
            padding: .9rem 1rem; font-weight: 550; margin: .4rem 0 1rem;
        }
        .review-score {
            color: #a4d05d; font-variant-numeric: tabular-nums;
            font-weight: 750;
        }
        .review-move {
            color: #f1eee8; font-variant-numeric: tabular-nums;
        }
        .review-badge {
            display: inline-block; min-width: 1.2rem; text-align: center;
            border-radius: 50%; color: #211e1b; font-size: .7rem;
            font-weight: 800; padding: .12rem;
        }
        .review-muted { color: #aaa39a; font-size: .85rem; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _game_selector():
    username = get_active_username(st.session_state)
    if not username:
        st.info("Set your Chess.com account in Settings to browse games.")
        return None, ""

    progress = get_import_progress(username)
    if progress is None:
        try:
            with st.spinner("Fetching your recent game summaries..."):
                result = import_recent_games(username)
            st.info(import_status_message(result))
        except Exception as error:
            st.error(f"Could not fetch recent games: {error}")
        progress = get_import_progress(username)

    games = get_recent_games(
        limit=get_game_count(username=username),
        username=username,
        include_pgn=False,
    )
    options = {
        (
            f"{game['white_player']} vs {game['black_player']} · "
            f"{game['result']} · {game['played_at'] or 'Date unavailable'} "
            f"· {game['time_control'] or game['time_class'] or 'Time control unavailable'} "
            f"· {'Rated' if game['rated'] == 1 else 'Unrated' if game['rated'] == 0 else 'Status unavailable'} "
            f"· #{game['id']}"
        ): game
        for game in games
    }

    if st.button(
        "Load More Games",
        key="load_more_chess_com_games",
        use_container_width=True,
        disabled=not progress or not progress["has_more"],
    ):
        try:
            result = load_more_games(username)
            st.session_state["game_import_notice"] = {
                "username": username.casefold(),
                "message": import_status_message(result),
            }
            st.rerun()
        except Exception as error:
            st.error(f"Could not load older games: {error}")

    notice = st.session_state.get("game_import_notice")
    if notice and notice["username"] == username.casefold():
        st.success(notice["message"])
        st.session_state.pop("game_import_notice", None)

    if not options:
        st.info("No games found for this account.")
        return None, username

    requested_id = st.session_state.get("review_game_id")
    selected_index = next(
        (
            index for index, game in enumerate(options.values())
            if game["id"] == requested_id
        ),
        0,
    )
    selected_game_label = st.selectbox(
        "Select a game",
        list(options),
        index=selected_index,
        key="review_game_select",
    )
    selected_game = options[selected_game_label]
    st.session_state["review_game_id"] = selected_game["id"]
    return selected_game, username


def _show_summary(selected_game, lessons, moves, rating, player_color):
    st.markdown("#### Game review")
    st.caption(
        f"{selected_game['white_player']} vs {selected_game['black_player']} "
        f"· {selected_game['played_at'] or 'Date unavailable'}"
    )

    board_column, panel_column = st.columns([1.2, 0.9], gap="large")
    with board_column:
        st.markdown('<div class="review-eyebrow">Game position</div>',
                    unsafe_allow_html=True)
        _render_board()
        st.caption(
            f"Playing as {player_color} · "
            f"{selected_game['time_control'] or 'Time control unavailable'}"
        )

    with panel_column:
        st.markdown(
            '<div class="review-callout">♟ &nbsp; Your coach has '
            f'{len(lessons)} position{"s" if len(lessons) != 1 else ""} '
            'to look at. Start a guided review whenever you’re ready.</div>',
            unsafe_allow_html=True,
        )
        st.markdown('<div class="review-card">', unsafe_allow_html=True)
        st.markdown("**Players**")
        white_column, black_column = st.columns(2)
        white_column.markdown(f"**{selected_game['white_player']}**")
        white_column.caption("White")
        black_column.markdown(f"**{selected_game['black_player']}**")
        black_column.caption("Black")
        st.markdown(
            f'<span class="review-muted">Your Rapid rating</span> '
            f'<span class="review-score">{rating}</span>',
            unsafe_allow_html=True,
        )
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown('<div class="review-card">', unsafe_allow_html=True)
        st.markdown("**Evaluation at coaching moments**")
        _render_eval_graph(lessons, len(moves))
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown('<div class="review-card">', unsafe_allow_html=True)
        st.markdown("**Move review**")
        counts = {label: 0 for label in CLASSIFICATION_COLORS}
        for move in moves:
            lesson = move["lesson"]
            if lesson:
                label = _classification_label(
                    lesson.get("classification")
                )
                counts[label] += 1
        for label, count in counts.items():
            color = CLASSIFICATION_COLORS[label]
            st.markdown(
                f'<span class="review-badge" style="background:{color}">'
                f'{label[0]}</span> &nbsp; {label} '
                f'<span class="review-muted">· {count}</span>',
                unsafe_allow_html=True,
            )
        st.caption(f"{len(moves)} half-moves in this game")
        st.markdown("</div>", unsafe_allow_html=True)

        if st.button(
            "Start Review",
            type="primary",
            use_container_width=True,
            key="start_game_review",
        ):
            st.session_state["review_mode"] = "active"
            st.session_state["review_move_index"] = 0
            st.rerun()


def _show_active_review(selected_game, lessons, moves, player_color):
    header_column, back_column = st.columns([3, 1])
    with header_column:
        st.markdown("#### Game Review")
    with back_column:
        if st.button("← Summary", use_container_width=True):
            st.session_state["review_mode"] = "summary"
            st.rerun()

    if not moves:
        st.info("This game has no moves to review.")
        return

    current_index = min(
        max(st.session_state.get("review_move_index", 0), 0),
        len(moves) - 1,
    )
    st.session_state["review_move_index"] = current_index
    current_move = moves[current_index]
    lesson = current_move["lesson"]
    board_column, panel_column = st.columns([1.2, 0.9], gap="large")

    with board_column:
        opponent = (
            selected_game["black_player"]
            if player_color == "White"
            else selected_game["white_player"]
        )
        st.markdown(
            f'<div class="review-card"><b>{escape(opponent)}</b>'
            f'<span class="review-muted"> · Opponent</span></div>',
            unsafe_allow_html=True,
        )
        _render_board(current_move)
        st.markdown(
            f'<div class="review-card"><b>You</b>'
            f'<span class="review-muted"> · {player_color} · '
            f'Move {current_move["move_number"]}</span></div>',
            unsafe_allow_html=True,
        )

    with panel_column:
        if lesson:
            label = _classification_label(lesson["classification"])
            score = _format_score(lesson["score_after"], player_color)
            explanation = lesson.get("explanation")
            if not explanation:
                explanation = (
                    "Stockfish evaluated this move and recorded its "
                    f"{label.lower()} classification."
                )
            st.markdown(
                '<div class="review-callout">'
                f'<b style="color:{CLASSIFICATION_COLORS[label]}">'
                f'{label}</b> &nbsp; · &nbsp; '
                f'<span class="review-score">{score}</span><br>'
                f'<span>{escape(explanation)}</span></div>',
                unsafe_allow_html=True,
            )
            source_labels = {
                "groq": "Groq",
                "ollama": "Ollama",
                "offline": "Offline fallback",
            }
            explanation_source = lesson.get("explanation_source")
            if explanation_source in source_labels:
                st.caption(
                    "Explanation: "
                    f"{source_labels[explanation_source]}"
                )
            suggested = lesson.get("recommended_move")
            if suggested:
                st.markdown(
                    f'**Played:** `{lesson["played_move"]}` &nbsp; '
                    f'**Suggested:** `{suggested}`'
                )
            else:
                st.markdown(
                    f'**Played:** `{lesson["played_move"]}` &nbsp; '
                    f'**Stockfish best:** '
                    f'`{lesson.get("engine_best_move") or "Unavailable"}`'
                )
        else:
            st.markdown(
                '<div class="review-callout">♟ &nbsp; '
                f'{current_move["color"]} played '
                f'<b>{current_move["san"]}</b>. Keep stepping through the '
                'game to review the next position.</div>',
                unsafe_allow_html=True,
            )

        st.markdown('<div class="review-card">', unsafe_allow_html=True)
        st.markdown("**Moves**")
        with st.container(height=245, border=False):
            for index in range(0, len(moves), 2):
                white_move = moves[index]
                black_move = moves[index + 1] if index + 1 < len(moves) else None
                number_column, white_column, black_column = st.columns(
                    [0.55, 1, 1],
                    vertical_alignment="center",
                )
                number_column.caption(f"{white_move['move_number']}.")
                for column, move in (
                    (white_column, white_move),
                    (black_column, black_move),
                ):
                    if move is None:
                        continue
                    badge = ""
                    if move["lesson"]:
                        label = _classification_label(
                            move["lesson"]["classification"]
                        )
                        badge = f" · {label[0]}"
                    selected = move["ply_index"] - 1 == current_index
                    column.button(
                        f"{move['san']}{badge}",
                        key=f"review_move_{selected_game['id']}_{move['ply_index']}",
                        type="primary" if selected else "secondary",
                        use_container_width=True,
                        on_click=lambda move_index=move["ply_index"] - 1: (
                            st.session_state.__setitem__(
                                "review_move_index", move_index
                            )
                        ),
                    )

        st.markdown("**Evaluation**")
        _render_eval_graph(lessons, len(moves), current_index)
        st.markdown("</div>", unsafe_allow_html=True)

        control_columns = st.columns(4)
        actions = (
            ("|‹", 0),
            ("‹", max(0, current_index - 1)),
            ("›", min(len(moves) - 1, current_index + 1)),
            ("›|", len(moves) - 1),
        )
        for column, (label, target_index) in zip(control_columns, actions):
            column.button(
                label,
                key=f"review_control_{selected_game['id']}_{label}",
                use_container_width=True,
                disabled=target_index == current_index and label in ("‹", "›"),
                on_click=lambda move_index=target_index: (
                    st.session_state.__setitem__(
                        "review_move_index", move_index
                    )
                ),
            )
        st.caption(f"Move {current_index + 1} of {len(moves)}")


def show_game_review():
    _panel_styles()
    st.title("♟ Game Review")
    st.caption("YOUR PERSONAL CHESS COACH")
    selected_game, username = _game_selector()
    if selected_game is None:
        return

    game_username = username.strip()
    player_color = _game_player_color(selected_game, game_username)
    if player_color is None:
        st.error(
            "The saved account username does not match either player in "
            "this game. Update the account username and import the game again."
        )
        return

    stored_review = get_game_review(
        game_username,
        selected_game["chess_com_game_id"],
    )
    if (
        stored_review is not None
        and st.session_state.get("analysed_game") != selected_game["id"]
    ):
        st.session_state["game_lessons"] = stored_review["lessons"]
        st.session_state["analysed_game"] = selected_game["id"]
        st.session_state["analysed_game_username"] = game_username.casefold()
        st.session_state["analysed_game_chess_com_id"] = (
            selected_game["chess_com_game_id"]
        )
        st.session_state["analysis_rating"] = stored_review["rating"]
        st.session_state["analysis_rating_username"] = game_username.casefold()

    analysis_key = (
        f"game_review_analysis:{game_username.casefold()}:"
        f"{selected_game['id']}"
    )
    analysis_in_progress = st.session_state.get(analysis_key, False)
    if stored_review is not None:
        review_column, reanalyze_column = st.columns(2)
        with review_column:
            review_requested = st.button(
                "Review Game",
                use_container_width=True,
                disabled=analysis_in_progress,
                key=f"review_game_action_{selected_game['id']}",
            )
    else:
        review_requested = st.button(
            "Review Game",
            use_container_width=True,
            disabled=analysis_in_progress,
            key=f"review_game_action_{selected_game['id']}",
        )
    reanalyze_requested = False
    if stored_review is not None:
        with reanalyze_column:
            reanalyze_requested = st.button(
                "Re-analyze Game",
                use_container_width=True,
                disabled=analysis_in_progress,
                key=f"reanalyze_game_action_{selected_game['id']}",
            )

    if (
        review_requested or reanalyze_requested
    ) and not analysis_in_progress:
        st.session_state[analysis_key] = True
        try:
            stored_review = get_game_review(
                game_username,
                selected_game["chess_com_game_id"],
            )
            if stored_review is not None and not reanalyze_requested:
                lessons = stored_review["lessons"]
                current_rating = stored_review["rating"]
            else:
                current_rating = (
                    stored_review["rating"]
                    if stored_review is not None
                    and stored_review["rating"] is not None
                    else get_current_rapid_rating(game_username)
                )
                pgn = get_game_pgn(selected_game["id"], game_username)
                if not pgn:
                    pgn = fetch_game_pgn(
                        selected_game.get("archive_url"),
                        selected_game["chess_com_game_id"],
                    )
                    pgn = save_game_pgn(
                        selected_game["id"],
                        game_username,
                        pgn,
                    )
                with st.spinner(
                    "Stockfish is analysing your game. This may take a while..."
                ):
                    move_analyses = analyze_game_for_review(
                        pgn,
                        player_color=player_color,
                        depth=18,
                    )
                    packet = build_review_packet(
                        {
                            "game_id": selected_game["chess_com_game_id"],
                            "white_player": selected_game["white_player"],
                            "black_player": selected_game["black_player"],
                            "me": game_username,
                            "my_colour": player_color,
                            "result": selected_game["result"] or "*",
                        },
                        pgn,
                        move_analyses,
                    )
                    save_review_packet(packet)

                    use_game_groq = (
                        is_llm_enabled()
                        and get_llm_provider() == "groq"
                    )
                    parsed_response = None
                    provider_explanations = {}
                    if use_game_groq and packet["explanation_requests"]:
                        raw_response = generate_game_response(packet)
                        if raw_response is not None:
                            parsed_response = parse_review_response(
                                raw_response,
                                packet,
                            )
                            provider_explanations = {
                                explanation["move_id"]:
                                explanation["explanation"]
                                for explanation in parsed_response.explanations
                            }
                    lessons = build_game_lessons(
                        move_analyses,
                        current_rating + 50,
                        depth=18,
                        include_all_moves=True,
                        allow_llm=not use_game_groq,
                        provider_explanations=provider_explanations,
                    )
                save_game_review(
                    game_username,
                    selected_game["chess_com_game_id"],
                    lessons,
                    rating=current_rating,
                )
                stored_review = {
                    "lessons": lessons,
                    "rating": current_rating,
                }
            st.session_state["game_lessons"] = lessons
            st.session_state["analysed_game"] = selected_game["id"]
            st.session_state["analysed_game_username"] = (
                game_username.casefold()
            )
            st.session_state["analysed_game_chess_com_id"] = (
                selected_game["chess_com_game_id"]
            )
            st.session_state["analysis_rating"] = current_rating
            st.session_state["analysis_rating_username"] = (
                game_username.casefold()
            )
            st.session_state["review_mode"] = "summary"
        except Exception as error:
            st.error(f"Analysis failed: {error}")
        finally:
            st.session_state.pop(analysis_key, None)

    if (
        st.session_state.get("analysed_game") != selected_game["id"]
        or st.session_state.get(
            "analysed_game_username",
            "",
        ).casefold() != game_username.casefold()
    ):
        st.info("Analyse this game to see its review and coaching notes.")
        return

    lessons = st.session_state.get("game_lessons", [])
    rating = (
        st.session_state.get("analysis_rating", 0)
        if st.session_state.get(
            "analysis_rating_username",
            "",
        ).casefold() == game_username.casefold()
        else 0
    )
    try:
        pgn = get_game_pgn(selected_game["id"], game_username)
        if not pgn:
            pgn = fetch_game_pgn(
                selected_game.get("archive_url"),
                selected_game["chess_com_game_id"],
            )
            pgn = save_game_pgn(
                selected_game["id"],
                game_username,
                pgn,
            )
        moves = _review_moves(pgn, lessons)
    except ValueError as error:
        st.error(str(error))
        return

    if st.session_state.get("review_mode") == "active":
        _show_active_review(selected_game, lessons, moves, player_color)
    else:
        _show_summary(selected_game, lessons, moves, rating, player_color)
