import io
import logging
import os
from contextlib import contextmanager

import chess
import chess.engine
import chess.pgn
import chess.polyglot

from core.engine import MIN_ANALYSIS_DEPTH, STOCKFISH_PATH
from core.evaluation import (
    classify_probability_loss,
    classify_move_outcome,
    describe_score,
    win_probability,
)
from core.move_features import has_brilliant_criteria

LOGGER = logging.getLogger(__name__)


def classify_move(loss):
    return classify_probability_loss(loss)


@contextmanager
def _open_book(opening_book):
    if isinstance(opening_book, (str, os.PathLike)):
        with chess.polyglot.open_reader(opening_book) as reader:
            yield reader
    else:
        yield opening_book


def _book_contains(reader, board):
    if reader is None:
        return False
    return next(reader.find_all(board), None) is not None


def _is_obvious_recapture(board, move):
    if not board.move_stack or not board.is_capture(move):
        return False

    before_last_move = board.copy()
    previous_move = before_last_move.pop()
    return (
        before_last_move.is_capture(previous_move)
        and move.to_square == previous_move.to_square
    )


def _scores_for_move(engine, board, move, depth):
    limit = chess.engine.Limit(depth=depth)
    results = engine.analyse(board, limit, multipv=2)
    if not isinstance(results, list):
        results = [results]
    if not results or not results[0].get("pv"):
        raise chess.engine.EngineError("Stockfish returned no principal variation")

    best_result = results[0]
    best_move = best_result["pv"][0]
    if move == best_move:
        played_result = best_result
    else:
        played_result = engine.analyse(
            board,
            limit,
            root_moves=[move],
        )
        if isinstance(played_result, list):
            if not played_result:
                raise chess.engine.EngineError(
                    "Stockfish returned no score for the played move"
                )
            played_result = played_result[0]

    return results, best_result, best_move, played_result


def _result_for_move(engine, board, move, depth):
    results, best_result, best_move, played_result = _scores_for_move(
        engine,
        board,
        move,
        depth,
    )
    mover = board.turn
    best_score = describe_score(best_result["score"], mover)
    played_score = describe_score(played_result["score"], mover)
    second_best_score = (
        describe_score(results[1]["score"], mover)
        if len(results) > 1
        else None
    )
    best_probability = win_probability(best_score)
    played_probability = win_probability(played_score)
    probability_loss = max(0.0, best_probability - played_probability)

    evidence = has_brilliant_criteria(
        board,
        move,
        win_probability_loss=probability_loss,
        played_win_probability=played_probability,
        second_best_win_probability=(
            win_probability(second_best_score)
            if second_best_score is not None
            else None
        ),
    )
    is_only_legal_move = board.legal_moves.count() == 1
    best_move_san = board.san(best_move)
    played_move_san = board.san(move)
    classification = classify_move_outcome(
        best_score,
        played_score,
        best_score,
        played_move=played_move_san,
        best_move=best_move_san,
        brilliant_evidence=evidence,
        second_best_score=second_best_score,
        is_only_legal_move=is_only_legal_move,
        is_obvious_recapture=_is_obvious_recapture(board, move),
    )
    candidates = []
    for candidate in results[:2]:
        if not candidate.get("pv"):
            continue
        candidate_move = candidate["pv"][0]
        candidate_score = describe_score(candidate["score"], mover)
        candidates.append({
            "move": board.san(candidate_move),
            "evaluation": (
                candidate_score["value"] / 100
                if candidate_score["type"] == "cp"
                else None
            ),
            "score": candidate_score,
            "win_probability": win_probability(candidate_score),
        })

    return {
        "score_before": best_score,
        "score_after": played_score,
        "score_after_best": best_score,
        "second_best_score": second_best_score,
        "best_move": best_move,
        "best_move_san": best_move_san,
        "played_move_san": played_move_san,
        "classification": classification,
        "candidate_moves": candidates,
        "brilliant_evidence": evidence,
        "best_result": best_result,
        "played_result": played_result,
    }


def analyse_game(
    pgn_text,
    depth=18,
    player_color=None,
    opening_book=None,
):
    if depth < MIN_ANALYSIS_DEPTH:
        raise ValueError(f"Analysis depth must be at least {MIN_ANALYSIS_DEPTH}")

    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise ValueError("Could not read PGN")

    if player_color is not None:
        normalized_color = str(player_color).lower()
        if normalized_color not in {"white", "black"}:
            raise ValueError("player_color must be 'White', 'Black', or None")
        selected_turn = normalized_color == "white"
    else:
        selected_turn = None

    board = game.board()
    results = []

    with (
        chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine,
        _open_book(opening_book) as book,
    ):
        for ply_index, move in enumerate(game.mainline_moves(), start=1):
            if move not in board.legal_moves:
                raise ValueError(f"Illegal PGN move at ply {ply_index}: {move}")

            position_before = board.copy()
            san_move = board.san(move)
            mover = board.turn
            if selected_turn is not None and mover != selected_turn:
                board.push(move)
                continue

            analysis = _result_for_move(engine, position_before, move, depth)
            board.push(move)
            is_book = _book_contains(book, board)
            classification = analysis["classification"]
            if is_book:
                classification["classification"] = "Book"

            best_probability = classification["best_win_probability"]
            played_probability = classification["played_win_probability"]
            probability_loss = classification["win_probability_loss"]
            fen = position_before.fen()
            player_name = "White" if mover == chess.WHITE else "Black"
            LOGGER.info(
                "fen=%s move=%s best_move=%s best_W=%.6f played_W=%.6f "
                "loss=%.6f label=%s",
                fen,
                san_move,
                analysis["best_move_san"],
                best_probability,
                played_probability,
                probability_loss,
                classification["classification"],
            )

            before_score = analysis["score_before"]
            played_score = analysis["score_after"]
            results.append({
                "move_number": position_before.fullmove_number,
                "player": player_name,
                "move": san_move,
                "played_move": san_move,
                "ply_index": ply_index,
                "fen": fen,
                "evaluation_before": (
                    before_score["value"] / 100
                    if before_score["type"] == "cp"
                    else None
                ),
                "evaluation_after": (
                    played_score["value"] / 100
                    if played_score["type"] == "cp"
                    else None
                ),
                "score_before": before_score,
                "score_after": played_score,
                "score_after_best": analysis["score_after_best"],
                "second_best_score": analysis["second_best_score"],
                "best_win_probability": best_probability,
                "played_win_probability": played_probability,
                "win_probability_loss": probability_loss,
                "centipawn_loss": classification["centipawn_loss"],
                "mate_loss": classification["mate_loss"],
                "classification": classification["classification"],
                "engine_best_move": analysis["best_move_san"],
                "brilliant_evidence": classification["brilliant_evidence"],
                "candidate_moves": analysis["candidate_moves"],
                "is_book": is_book,
                "depth": depth,
            })

    return results


def recheck_blunders(pgn_text, analysis_results, depth=24):
    if depth < MIN_ANALYSIS_DEPTH:
        raise ValueError(f"Analysis depth must be at least {MIN_ANALYSIS_DEPTH}")

    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        raise ValueError("Could not read PGN")
    positions_by_ply = {}
    board = game.board()
    for ply_index, move in enumerate(game.mainline_moves(), start=1):
        positions_by_ply[ply_index] = board.copy()
        board.push(move)
    blunders = [
        result
        for result in analysis_results
        if result["classification"] == "Blunder"
    ]
    checks = []
    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as engine:
        for blunder in blunders:
            ply_index = blunder["ply_index"]
            board = positions_by_ply[ply_index]
            move = board.parse_san(blunder["move"])
            analysis = _result_for_move(engine, board, move, depth)
            check = {
                "ply_index": ply_index,
                "fen": blunder["fen"],
                "move": blunder["move"],
                "best_move": analysis["best_move_san"],
                "best_win_probability": (
                    analysis["classification"]["best_win_probability"]
                ),
                "played_win_probability": (
                    analysis["classification"]["played_win_probability"]
                ),
                "win_probability_loss": (
                    analysis["classification"]["win_probability_loss"]
                ),
                "classification": analysis["classification"]["classification"],
                "depth": depth,
            }
            LOGGER.info(
                "depth24_recheck fen=%s move=%s best_move=%s best_W=%.6f "
                "played_W=%.6f loss=%.6f label=%s",
                check["fen"],
                check["move"],
                check["best_move"],
                check["best_win_probability"],
                check["played_win_probability"],
                check["win_probability_loss"],
                check["classification"],
            )
            checks.append(check)
    return checks
