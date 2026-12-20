from core.position_extractor import extract_position

pgn = """
[Event "Test Game"]
[White "Player"]
[Black "Opponent"]
[Result "*"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 *
"""

position = extract_position(pgn, 3)

print("Position extracted")
print("------------------")

print("Player:", position["player"])
print("Move number:", position["move_number"])
print("Played move:", position["played_move"])
print("FEN:", position["fen"])

print("\nBoard:")
print(position["board"])