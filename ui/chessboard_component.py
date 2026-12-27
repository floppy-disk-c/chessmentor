from functools import lru_cache
from pathlib import Path

import chess
import streamlit.components.v1 as components


_COMPONENT_PATH = Path(__file__).with_name("chessboard")


@lru_cache(maxsize=1)
def _component():
    return components.declare_component(
        "chessmentor_interactive_chessboard",
        path=str(_COMPONENT_PATH),
    )


def interactive_chessboard(
    board,
    *,
    key,
    orientation,
    arrows=(),
    highlighted_squares=(),
    allow_moves=True,
    animate_moves=False,
    animation_sequence=(),
):
    legal_moves = [move.uci() for move in board.legal_moves] if allow_moves else []
    return _component()(
        fen=board.fen(),
        orientation="black" if orientation == chess.BLACK else "white",
        legal_moves=legal_moves,
        last_move=(
            [board.peek().uci()[:2], board.peek().uci()[2:4]]
            if board.move_stack
            else None
        ),
        last_move_uci=board.peek().uci() if board.move_stack else None,
        arrows=list(arrows),
        highlighted_squares=list(highlighted_squares),
        animate_moves=bool(animate_moves),
        animation_sequence=list(animation_sequence),
        key=key,
        default=None,
    )
