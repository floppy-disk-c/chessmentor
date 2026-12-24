import json
import random
from pathlib import Path

import chess
import chess.svg
import streamlit as st

DATA = Path("data/benchmark/lichess_pin_1000.jsonl")
REPORT = Path("data/benchmark/pin_1000_detection_report.json")

st.set_page_config(
    page_title="ChessMentor Pin Audit",
    layout="wide",
)

st.title("ChessMentor — Pin Recognition Audit")
st.caption("Visual verification of absolute and relative pins.")

# Load puzzles and detection report.
with DATA.open(encoding="utf-8") as f:
    puzzles = {
        p["PuzzleId"]: p
        for p in map(json.loads, f)
    }

with REPORT.open(encoding="utf-8") as f:
    report = json.load(f)

events = report["pin_events"]

# Select a balanced sample.
rng = random.Random(20261223)
samples = []
used = set()

buckets = [
    ("ABSOLUTE", "BEFORE_MOVE"),
    ("ABSOLUTE", "AFTER_MOVE"),
    ("RELATIVE", "BEFORE_MOVE"),
    ("RELATIVE", "AFTER_MOVE"),
]

for kind, phase in buckets:
    candidates = [
        e for e in events
        if e["kind"] == kind
        and e["Phase"] == phase
        and e["PuzzleId"] not in used
    ]

    rng.shuffle(candidates)

    selected = candidates[:5]
    samples.extend(selected)

    used.update(e["PuzzleId"] for e in selected)

# Fill remaining places if some categories are sparse.
remaining = [
    e for e in events
    if e["PuzzleId"] not in used
]

rng.shuffle(remaining)

for event in remaining:
    if len(samples) >= 20:
        break

    samples.append(event)
    used.add(event["PuzzleId"])

if not samples:
    st.error("No pin events found.")
    st.stop()

labels = [
    (
        f"{e['kind']} | {e['PuzzleId']} | "
        f"{e['Phase']} | Move {e['SolutionMoveNumber']}"
    )
    for e in samples
]

selected = st.selectbox("Select a puzzle", labels)
event = samples[labels.index(selected)]

p = puzzles[event["PuzzleId"]]

# Reconstruct the position surrounding the solver's move.
board_before = chess.Board(p["FEN"])

target_ply = 2 * event["SolutionMoveNumber"] - 1

try:
    for uci in p["MovesUCI"][:target_ply]:
        move = chess.Move.from_uci(uci)

        if move not in board_before.legal_moves:
            raise ValueError(f"Illegal move: {uci}")

        board_before.push(move)

    solver_move = chess.Move.from_uci(
        p["MovesUCI"][target_ply]
    )

    if solver_move not in board_before.legal_moves:
        raise ValueError("Solver move is illegal.")

    solver_san = board_before.san(solver_move)

    board_after = board_before.copy()
    board_after.push(solver_move)

except Exception as exc:
    st.error(f"Position reconstruction failed: {exc}")
    st.stop()

# Load the exact position used by the detector.
pin_board = chess.Board(event["FEN"])

attacker = chess.parse_square(event["attacker_sq"])
pinned = chess.parse_square(event["pinned_sq"])
rear = chess.parse_square(event["rear_sq"])

# Header.
st.subheader(f"Puzzle {event['PuzzleId']}")

c1, c2, c3, c4 = st.columns(4)

c1.metric("Rating", p["Rating"])
c2.metric("Pin type", event["kind"])
c3.metric("Solution move", event["SolutionMoveNumber"])
c4.metric("Expected SEE", event["expected_gain"])

st.markdown(
    f"[Open original Lichess puzzle]"
    f"(https://lichess.org/training/{event['PuzzleId']})"
)

st.write("**Lichess themes:**", ", ".join(p["LichessThemes"]))
st.write("**Solver move:**", solver_san)
st.write("**Detection phase:**", event["Phase"])

# Board display.
left, right = st.columns(2)

with left:
    st.subheader("Position analysed by detector")

    arrows = [
        chess.svg.Arrow(attacker, pinned),
        chess.svg.Arrow(pinned, rear),
    ]

    svg = chess.svg.board(
        pin_board,
        arrows=arrows,
        coordinates=True,
        size=480,
    )

    st.image(
        svg,
        width=480,
        alt="Chessboard showing attacker, pinned piece and rear target.",
    )

with right:
    if event["Phase"] == "BEFORE_MOVE":
        st.subheader("After the solver's move")
        context_board = board_after
    else:
        st.subheader("Before the solver's move")
        context_board = board_before

    context_svg = chess.svg.board(
        context_board,
        coordinates=True,
        size=480,
    )

    st.image(
        context_svg,
        width=480,
        alt="Chessboard showing the surrounding puzzle position.",
    )

# Pin details.
st.divider()
st.subheader("Detected alignment")

st.write(f"**A — Attacker:** {event['attacker_piece']} on {event['attacker_sq']}")
st.write(f"**B — Pinned piece:** {event['pinned_piece']} on {event['pinned_sq']}")
st.write(f"**C — Rear target:** {event['rear_piece']} on {event['rear_sq']}")

st.write("**Direction:**", event["direction"])
st.write("**Higher-value target:**", event["higher_value_target"])
st.write("**Rear target undefended:**", event["rear_piece_undefended"])
st.write("**Pinned piece can capture attacker:**", event["pinned_piece_can_capture_attacker"])
st.write("**SEE of rear target:**", event["expected_gain"])

st.write("**Pseudo-legal off-ray moves:**", event["pseudo_legal_off_ray_moves"])
st.write("**Legal off-ray moves:**", event["legal_off_ray_moves"])

st.info(event["reason"])

st.divider()

st.caption(
    f"Audit example {labels.index(selected) + 1} of {len(samples)}"
)
