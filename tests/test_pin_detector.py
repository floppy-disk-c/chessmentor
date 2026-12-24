import chess
from core.tactical_detection.pin_detector import detect_pins

# Test 1: Absolute pin
board = chess.Board(
    "k7/n7/8/8/8/8/8/R6K w - - 0 1"
)
pins = detect_pins(board, chess.WHITE)

assert any(
    p.kind == "ABSOLUTE"
    and p.attacker_sq == "a1"
    and p.pinned_sq == "a7"
    and p.rear_sq == "a8"
    for p in pins
)
print("PASS: Absolute pin detected.")

# Test 2: Profitable relative pin
board = chess.Board(
    "q6k/n7/8/8/8/8/8/R6K w - - 0 1"
)
pins = detect_pins(board, chess.WHITE)

assert any(
    p.kind == "RELATIVE"
    and p.attacker_sq == "a1"
    and p.pinned_sq == "a7"
    and p.rear_sq == "a8"
    and p.expected_gain >= 1.0
    for p in pins
)
print("PASS: Profitable relative pin detected.")

# Test 3: Pinned piece can profitably capture attacker
board = chess.Board(
    "q6k/r7/8/8/8/8/8/R6K w - - 0 1"
)
pins = detect_pins(board, chess.WHITE)

assert not any(
    p.kind == "RELATIVE"
    and p.attacker_sq == "a1"
    and p.pinned_sq == "a7"
    and p.rear_sq == "a8"
    for p in pins
)
print("PASS: Unsafe relative pin rejected.")

print("\nALL THREE CORE TESTS PASSED.")
