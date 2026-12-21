import logging
from unittest.mock import MagicMock, call, patch

import chess
from chess.engine import Cp, PovScore
import pytest

from core.analyser import _is_obvious_recapture, analyse_game


def _engine_context(engine):
    context = MagicMock()
    context.__enter__.return_value = engine
    return context


def test_analyse_game_scores_played_move_from_same_root_at_required_depth(
    caplog,
):
    caplog.set_level(logging.INFO)
    engine = MagicMock()
    engine.analyse.side_effect = [
        [
            {
                "score": PovScore(Cp(100), chess.WHITE),
                "pv": [chess.Move.from_uci("g1f3")],
            },
            {
                "score": PovScore(Cp(80), chess.WHITE),
                "pv": [chess.Move.from_uci("d2d4")],
            },
        ],
        {"score": PovScore(Cp(70), chess.WHITE)},
    ]
    root_fen = chess.Board().fen()
    pgn = '[Event "Test"]\n[Result "*"]\n\n1. e4 *'

    with patch(
        "core.analyser.chess.engine.SimpleEngine.popen_uci",
        return_value=_engine_context(engine),
    ):
        results = analyse_game(pgn)

    assert len(results) == 1
    assert results[0]["depth"] == 18
    assert results[0]["engine_best_move"] == "Nf3"
    assert results[0]["best_win_probability"] > results[0][
        "played_win_probability"
    ]
    assert results[0]["classification"] == "Good"
    assert engine.analyse.call_args_list == [
        call(
            engine.analyse.call_args_list[0].args[0],
            chess.engine.Limit(depth=18),
            multipv=2,
        ),
        call(
            engine.analyse.call_args_list[0].args[0],
            chess.engine.Limit(depth=18),
            root_moves=[chess.Move.from_uci("e2e4")],
        ),
    ]
    assert engine.analyse.call_args_list[0].args[0].fen() == root_fen
    assert engine.analyse.call_args_list[1].args[0].fen() == root_fen
    assert "fen=" in caplog.text
    assert "move=e4" in caplog.text
    assert "best_move=Nf3" in caplog.text
    assert "best_W=" in caplog.text
    assert "played_W=" in caplog.text
    assert "loss=" in caplog.text
    assert "label=Good" in caplog.text


def test_analyse_game_reuses_top_move_score_without_second_search():
    engine = MagicMock()
    engine.analyse.return_value = [
        {
            "score": PovScore(Cp(20), chess.WHITE),
            "pv": [chess.Move.from_uci("e2e4")],
        },
        {
            "score": PovScore(Cp(10), chess.WHITE),
            "pv": [chess.Move.from_uci("d2d4")],
        },
    ]

    with patch(
        "core.analyser.chess.engine.SimpleEngine.popen_uci",
        return_value=_engine_context(engine),
    ):
        results = analyse_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 *',
            depth=18,
        )

    assert len(results) == 1
    assert results[0]["classification"] == "Best"
    assert engine.analyse.call_count == 1
    engine.analyse.assert_called_once_with(
        engine.analyse.call_args.args[0],
        chess.engine.Limit(depth=18),
        multipv=2,
    )


def test_opening_book_label_uses_position_after_played_move():
    engine = MagicMock()
    engine.analyse.return_value = [
        {
            "score": PovScore(Cp(0), chess.WHITE),
            "pv": [chess.Move.from_uci("e2e4")],
        },
        {
            "score": PovScore(Cp(-10), chess.WHITE),
            "pv": [chess.Move.from_uci("d2d4")],
        },
    ]
    class BookReader:
        def find_all(self, board):
            self.position = board.copy()
            return iter([object()])

    book = BookReader()

    with patch(
        "core.analyser.chess.engine.SimpleEngine.popen_uci",
        return_value=_engine_context(engine),
    ):
        results = analyse_game(
            '[Event "Test"]\n[Result "*"]\n\n1. e4 *',
            opening_book=book,
        )

    assert results[0]["classification"] == "Book"
    assert results[0]["is_book"] is True
    assert book.position.peek() == chess.Move.from_uci("e2e4")


def test_obvious_recapture_detection_uses_previous_capture_square():
    board = chess.Board("3r3k/8/8/8/3R4/8/8/3RK3 b - - 0 1")
    board.push_san("Rxd4")
    recapture = board.parse_san("Rxd4")

    assert _is_obvious_recapture(board, recapture) is True


def test_analyse_game_filters_to_selected_player_with_black_pov():
    engine = MagicMock()
    engine.analyse.side_effect = [
        [
            {
                "score": PovScore(Cp(-20), chess.WHITE),
                "pv": [chess.Move.from_uci("e7e5")],
            },
            {
                "score": PovScore(Cp(-40), chess.WHITE),
                "pv": [chess.Move.from_uci("c7c5")],
            },
        ],
    ]
    pgn = '[Event "Test"]\n[Result "*"]\n\n1. e4 e5 *'

    with patch(
        "core.analyser.chess.engine.SimpleEngine.popen_uci",
        return_value=_engine_context(engine),
    ):
        results = analyse_game(pgn, player_color="Black")

    assert len(results) == 1
    assert results[0]["player"] == "Black"
    assert results[0]["move"] == "e5"
    assert results[0]["score_before"]["value"] == 20
    assert results[0]["score_after"]["value"] == 20


@pytest.mark.parametrize("depth", [0, 12, 17])
def test_analyse_game_rejects_depth_below_requirement(depth):
    with pytest.raises(ValueError, match="at least 18"):
        analyse_game('[Event "Test"]\n[Result "*"]\n\n1. e4 *', depth=depth)
