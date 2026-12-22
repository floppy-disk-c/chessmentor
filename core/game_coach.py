import io
import logging

import chess
import chess.pgn
import chess.engine

from core.analyser import (
    _book_contains,
    _open_book,
    _result_for_move,
)
from core.engine import MIN_ANALYSIS_DEPTH, STOCKFISH_PATH
from core.evaluation import classify_probability_loss
from core.lesson import generate_lesson
from core.move_selection import select_move_for_explanation

LOGGER = logging.getLogger(__name__)


def classify_move(loss):
    return classify_probability_loss(loss)


def _san_variation(board, moves):
    if not moves:
        return None

    variation_board = board.copy()
    san_moves = []
    for variation_move in moves:
        if variation_move not in variation_board.legal_moves:
            return None
        san_moves.append(variation_board.san(variation_move))
        variation_board.push(variation_move)
    return san_moves


def _available_principal_variations(
    board,
    played_move,
    best_move,
    played_result,
    best_result,
    before_result,
):
    variations = {}
    for move, result, fallback in (
        (played_move, played_result, None),
        (
            best_move,
            best_result,
            before_result.get("pv"),
        ),
    ):
        if move is None:
            continue
        continuation = result.get("pv") or fallback
        if continuation:
            moves = [move] + (
                continuation
                if continuation[0] != move
                else continuation[1:]
            )
            san_line = _san_variation(board, moves)
            if san_line:
                variations[san_line[0]] = san_line
    return variations


def analyze_game_for_review(
    pgn_text,
    player_color="White",
    depth=18,
    opening_book=None,
):
    if depth < MIN_ANALYSIS_DEPTH:
        raise ValueError(f"Analysis depth must be at least {MIN_ANALYSIS_DEPTH}")

    game = chess.pgn.read_game(io.StringIO(pgn_text))

    if game is None:
        raise ValueError("Could not read PGN")

    board = game.board()

    normalized_color = str(player_color).lower()
    if normalized_color not in {"white", "black"}:
        raise ValueError("player_color must be 'White' or 'Black'")
    player_turn = normalized_color == "white"

    move_analyses = []

    with (
        chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine,
        _open_book(opening_book) as book,
    ):

        for ply_index, move in enumerate(
            game.mainline_moves(), start=1
        ):

            current_player = board.turn

            # Save the exact position before the move
            position_before = board.copy()

            played_move = board.san(move)

            if current_player == player_turn:
                analysis = _result_for_move(engine, position_before, move, depth)
                board.push(move)
                is_book = _book_contains(book, board)
                classification_result = analysis["classification"]
                if is_book:
                    classification_result["classification"] = "Book"
                classification = classification_result["classification"]
                score_before = analysis["score_before"]
                score_after = analysis["score_after"]
                score_after_best = analysis["score_after_best"]
                best_move = analysis["best_move"]
                engine_best_move = analysis["best_move_san"]
                candidate_moves = analysis["candidate_moves"]
                centipawn_loss = classification_result["centipawn_loss"]
                selection = select_move_for_explanation(classification)
                principal_variations = _available_principal_variations(
                    position_before,
                    move,
                    best_move,
                    analysis["played_result"],
                    analysis["best_result"],
                    analysis["best_result"],
                )

                LOGGER.info(
                    "fen=%s move=%s best_move=%s best_W=%.6f played_W=%.6f "
                    "loss=%.6f label=%s",
                    position_before.fen(),
                    played_move,
                    engine_best_move,
                    classification_result["best_win_probability"],
                    classification_result["played_win_probability"],
                    classification_result["win_probability_loss"],
                    classification,
                )
                move_result = {
                    "move_id": f"M{ply_index:03d}",
                    "ply_index": ply_index,
                    "move_number": position_before.fullmove_number,
                    "player": player_color,
                    "played_move": played_move,
                    "centipawn_loss": centipawn_loss,
                    "best_win_probability": (
                        classification_result["best_win_probability"]
                    ),
                    "played_win_probability": (
                        classification_result["played_win_probability"]
                    ),
                    "win_probability_loss": (
                        classification_result["win_probability_loss"]
                    ),
                    "second_best_score": analysis["second_best_score"],
                    "mate_loss": classification_result["mate_loss"],
                    "classification": classification,
                    "score_before": score_before,
                    "score_after": score_after,
                    "score_after_best": score_after_best,
                    "engine_best_move": engine_best_move,
                    "candidate_moves": candidate_moves,
                    "is_book": is_book,
                    "depth": depth,
                    "brilliant_evidence": (
                        classification_result["brilliant_evidence"]
                    ),
                    "fen": position_before.fen(),
                    "available_principal_variations": principal_variations,
                    **selection,
                }
                move_analyses.append(move_result)

            else:

                # Opponent's move
                board.push(move)

    return move_analyses


def build_game_lessons(
    move_analyses,
    target_rating,
    depth=18,
    *,
    include_all_moves=False,
    allow_llm=True,
    provider_explanations=None,
):
    lessons = []
    for move_result in move_analyses:
        if not move_result["should_explain"]:
            if include_all_moves:
                lessons.append(dict(move_result))
            continue

        position_before = chess.Board(move_result["fen"])
        lesson = generate_lesson(
            position_before,
            target_rating,
            depth,
            played_move=move_result["played_move"],
            evaluation_before=move_result["score_before"],
            evaluation_after=move_result["score_after"],
            candidates=move_result["candidate_moves"],
            evaluation_after_best=move_result["score_after_best"],
            classification=move_result["classification"],
            centipawn_loss=move_result["centipawn_loss"],
            win_probability_loss=move_result["win_probability_loss"],
            mate_loss=move_result["mate_loss"],
            brilliant_evidence=move_result["brilliant_evidence"],
            principal_variations=move_result[
                "available_principal_variations"
            ],
            selection_reasons=move_result["selection_reasons"],
            selection_priority=move_result["selection_priority"],
            allow_llm=allow_llm,
            provider_explanation=(provider_explanations or {}).get(
                move_result["move_id"]
            ),
            provider_source=(
                "groq"
                if move_result["move_id"] in (provider_explanations or {})
                else None
            ),
        )
        result = {
            **move_result,
            "recommended_move": lesson["recommended_move"],
            "explanation": lesson["explanation"],
            "explanation_source": lesson.get("explanation_source"),
            "principal_variations": lesson.get(
                "principal_variations",
                move_result["available_principal_variations"],
            ),
        }
        lessons.append(result)
    return lessons


def coach_game(
    pgn_text,
    target_rating,
    player_color="White",
    depth=18,
    include_all_moves=False,
    opening_book=None,
):
    move_analyses = analyze_game_for_review(
        pgn_text,
        player_color=player_color,
        depth=depth,
        opening_book=opening_book,
    )
    return build_game_lessons(
        move_analyses,
        target_rating,
        depth,
        include_all_moves=include_all_moves,
    )