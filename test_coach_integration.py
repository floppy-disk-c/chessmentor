import chess

from core.chess_com import get_current_rapid_rating
from core.coaching import get_coaching_stages
from core.engine import get_candidate_moves
from core.coach import select_coaching_move


USERNAME = "charankarthikeya2009"

# 1. Get your current Rapid rating
current_rating = get_current_rapid_rating(USERNAME)

# 2. Calculate coaching stages
stages = get_coaching_stages(current_rating)

# Select Stage 1 for now
target_rating = stages[1]

# 3. Analyse a chess position
board = chess.Board()

candidates = get_candidate_moves(
    board.fen(),
    depth=12,
    multipv=3
)

# 4. Select a coaching move
result = select_coaching_move(
    board,
    candidates,
    target_rating
)

print("\nCHESSMENTOR COACHING TEST")
print("-------------------------")

print("Current Rapid rating:", current_rating)
print("Coaching target:", target_rating)

print("\nStockfish candidates:")

for candidate in candidates:
    print(candidate)

print("\nCoaching recommendation:")

for key, value in result.items():
    print(f"{key}: {value}")