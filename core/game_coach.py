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


def coach_game(
    pgn_text,
    target_rating,
    player_color="White",
    depth=18,
    include_all_moves=False,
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

    lessons = []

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
                    **selection,
                }

                if selection["should_explain"]:
                    principal_variations = _available_principal_variations(
                        position_before,
                        move,
                        best_move,
                        analysis["played_result"],
                        analysis["best_result"],
                        analysis["best_result"],
                    )

                    lesson = generate_lesson(
                        position_before,
                        target_rating,
                        depth,
                        played_move=played_move,
                        evaluation_before=score_before,
                        evaluation_after=score_after,
                        candidates=candidate_moves,
                        evaluation_after_best=score_after_best,
                        classification=classification,
                        centipawn_loss=centipawn_loss,
                        win_probability_loss=(
                            classification_result["win_probability_loss"]
                        ),
                        mate_loss=classification_result["mate_loss"],
                        brilliant_evidence=(
                            classification_result["brilliant_evidence"]
                        ),
                        principal_variations=principal_variations,
                        selection_reasons=selection["selection_reasons"],
                        selection_priority=selection["selection_priority"],
                    )

                    move_result.update({
                        "recommended_move": lesson["recommended_move"],
                        "explanation": lesson["explanation"],
                        "principal_variations": lesson.get(
                            "principal_variations",
                            principal_variations,
                        ),
                    })
                    lessons.append(move_result)
                elif include_all_moves:
                    lessons.append(move_result)
                else:
                    continue

                if not include_all_moves:
                    continue

            else:

                # Opponent's move
                board.push(move)

    if include_all_moves:
        return lessons
    return lessons