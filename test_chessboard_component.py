import chess

from ui import chessboard_component
from ui.opening_academy import _annotation_marks, _consume_board_event


def test_component_receives_fen_legal_uci_orientation_and_annotations(monkeypatch):
    seen = {}
    event = {"eventId": "event-1", "uci": "e2e4", "fen": chess.Board().fen()}

    def fake_component(**props):
        seen.update(props)
        return event

    monkeypatch.setattr(chessboard_component, "_component", lambda: fake_component)
    board = chess.Board()
    result = chessboard_component.interactive_chessboard(
        board,
        key="board-test",
        orientation=chess.BLACK,
        arrows=[{"from": "e2", "to": "e4", "color": "#81b64c"}],
        highlighted_squares=["e4"],
    )

    assert result == event
    assert seen["fen"] == board.fen()
    assert "e2e4" in seen["legal_moves"]
    assert seen["orientation"] == "black"
    assert seen["arrows"][0]["from"] == "e2"
    assert seen["highlighted_squares"] == ["e4"]
    assert seen["key"] == "board-test"
    assert seen["animate_moves"] is False


def test_component_animation_is_opt_in_and_carries_opponent_sequence(monkeypatch):
    seen = {}

    def fake_component(**props):
        seen.update(props)

    monkeypatch.setattr(chessboard_component, "_component", lambda: fake_component)
    board = chess.Board()
    board.push_uci("e2e4")
    reply = board.copy()
    reply.push_uci("e7e5")
    sequence = [{"uci": "e7e5", "fen": reply.fen()}]
    chessboard_component.interactive_chessboard(
        board,
        key="animated-board",
        orientation=chess.BLACK,
        animate_moves=True,
        animation_sequence=sequence,
    )

    assert seen["orientation"] == "black"
    assert seen["last_move_uci"] == "e2e4"
    assert seen["animate_moves"] is True
    assert seen["animation_sequence"] == sequence


def test_component_output_is_deduplicated_and_checked_against_python_board():
    board = chess.Board()
    state = {}
    event = {"eventId": "unique-1", "uci": "e2e4", "fen": board.fen()}

    accepted = _consume_board_event(event, "board", board, state)
    assert accepted["status"] == "legal"
    assert accepted["move"] == chess.Move.from_uci("e2e4")
    assert _consume_board_event(event, "board", board, state) is None

    illegal = _consume_board_event(
        {"eventId": "unique-2", "uci": "e2e5", "fen": board.fen()},
        "board",
        board,
        state,
    )
    assert illegal["status"] == "illegal_move"

    stale = _consume_board_event(
        {"eventId": "unique-3", "uci": "e2e4", "fen": chess.Board().fen() + " stale"},
        "board",
        board,
        state,
    )
    assert stale["status"] == "stale_position"


def test_source_annotation_arrows_and_square_highlights_are_forwarded():
    arrows, highlighted = _annotation_marks(
        "Plan [%cal Ge2e4,Rd7d5] [%csl Gd4,Rf6]"
    )

    assert arrows == [
        {"from": "e2", "to": "e4", "color": "#81b64c"},
        {"from": "d7", "to": "d5", "color": "#df7470"},
    ]
    assert highlighted == ["d4", "f6"]
