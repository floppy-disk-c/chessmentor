import chess
from core.tactical_detection.pin_detector import detect_pins


# TEST 1: Friendly blocker between attacker and pinned piece.
board = chess.Board(
    "7k/n7/8/8/P7/8/8/R6K w - - 0 1"
)

pins = detect_pins(board, chess.WHITE)

assert not any(
    p.attacker_sq == "a1" and p.pinned_sq == "a7"
    for p in pins
)

print("PASS: Friendly blocker before pinned piece.")


# TEST 2: Friendly blocker between pinned piece and rear target.
board = chess.Board(
    "q6k/8/P7/8/n7/8/8/R6K w - - 0 1"
)

pins = detect_pins(board, chess.WHITE)

assert not any(
    p.attacker_sq == "a1"
    and p.pinned_sq == "a4"
    and p.rear_sq == "a8"
    for p in pins
)

print("PASS: Friendly blocker before rear target.")


# TEST 3: Equal-value, defended rear piece.
board = chess.Board(
    "B6k/1q6/8/8/n7/8/8/R6K w - - 0 1"
)

pins = detect_pins(board, chess.WHITE)

assert not any(
    p.kind == "RELATIVE"
    and p.attacker_sq == "a1"
    and p.pinned_sq == "a4"
    and p.rear_sq == "a8"
    for p in pins
)

print("PASS: Equal-value defended target rejected.")


# TEST 4: Legitimate diagonal bishop pin.
board = chess.Board(
    "7k/8/8/4q3/8/2n5/8/B6K w - - 0 1"
)

pins = detect_pins(board, chess.WHITE)

assert any(
    p.kind == "RELATIVE"
    and p.attacker_sq == "a1"
    and p.pinned_sq == "c3"
    and p.rear_sq == "e5"
    for p in pins
)

print("PASS: Diagonal bishop pin detected.")

print("\nALL FOUR GEOMETRY TESTS PASSED.")
