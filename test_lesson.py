import chess

from core.lesson import generate_lesson

board = chess.Board()

target_rating = 457

lesson = generate_lesson(
    board,
    target_rating,
    depth=12
)

print("\n========== CHESSMENTOR LESSON ==========")

print("\nTarget rating:", lesson["target_rating"])

print("\nStockfish's best move:")
print(lesson["engine_best_move"])

print("\nChessMentor's recommendation:")
print(lesson["recommended_move"])

print("\nTeaching reasons:")
print(lesson["teaching_reasons"])

print("\nExplanation:")
print(lesson["explanation"])

print("\nAll candidate moves:")
for candidate in lesson["candidates"]:
    print(candidate)

print("\n========================================")