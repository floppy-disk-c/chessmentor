import chess

from core.move_features import evaluate_move_features

# White pawn on e4, Black pawn on d5
board = chess.Board(
    "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
)

# White pawn captures Black pawn
move = chess.Move.from_uci("e4d5")

features = evaluate_move_features(board, move)

print("Move: exd5")
print("Features:")

for name, value in features.items():
    print(f"{name}: {value}")