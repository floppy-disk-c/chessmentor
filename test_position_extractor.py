import chess

from core.position_extractor import extract_position

pgn = """
[Event "Test Game"]
[White "Player"]
[Black "Opponent"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 *
"""

position = extract_position(pgn, 3)

expected_board = chess.Board()
expected_board.push_san("e4")
expected_board.push_san("e5")

assert position["board"] == expected_board
assert position["fen"] == expected_board.fen()
assert position["player"] == "White"
assert position["full_move_number"] == 2
assert position["played_move"] == "Nf3"

print("Position extracted")
print("------------------")

print("Player:", position["player"])
print("Move number:", position["full_move_number"])
print("Played move:", position["played_move"])
print("FEN:", position["fen"])

print("\nBoard:")
print(position["board"])