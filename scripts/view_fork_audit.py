import json
import random
from pathlib import Path

import chess
import chess.svg
import streamlit as st
import streamlit.components.v1 as components

DATA = Path("data/benchmark/lichess_fork_1000.jsonl")
REPORT = Path("data/benchmark/fork_stockfish_candidates_report.json")

st.set_page_config(
    page_title="Fork Audit Viewer",
    layout="wide",
)

st.title("ChessMentor — Fork Audit")
st.caption("Visually inspect Stockfish-detected forks.")

# Load data
with DATA.open(encoding="utf-8") as f:
    puzzles = {p["PuzzleId"]: p for p in map(json.loads, f)}

with REPORT.open(encoding="utf-8") as f:
    report = json.load(f)

# Select one event per puzzle, using official solution moves.
groups = {True: {}, False: {}}

for event in report["events"]:
    if not event["official_move_is_candidate"]:
        continue

    status = event["fork"]["is_profitable"]

    if status in groups:
        groups[status].setdefault(event["PuzzleId"], event)

rng = random.Random(20261223)

samples = []

for status in [False, True]:
    entries = list(groups[status].values())
    samples.extend(rng.sample(entries, min(10, len(entries))))

# Fill remaining slots if one category has fewer than ten puzzles.
if len(samples) < 20:
    remaining = [
        event
        for group in groups.values()
        for event in group.values()
        if event not in samples
    ]
    samples.extend(
        rng.sample(remaining, min(20 - len(samples), len(remaining)))
    )

if not samples:
    st.error("No audit examples found.")
    st.stop()

# Puzzle selector
labels = []

for event in samples:
    status = "NON-LOSING" if event["fork"]["is_profitable"] else "NEGATIVE"
    labels.append(
        f"{status} | {event['PuzzleId']} | "
        f"Move {event['solution_move_number']}"
    )

selected_label = st.selectbox("Choose a puzzle", labels)
event = samples[labels.index(selected_label)]

p = puzzles[event["PuzzleId"]]
fork = event["fork"]

# Reconstruct the position immediately before the detected move.
board = chess.Board(p["FEN"])
target_ply = 2 * event["solution_move_number"] - 1

try:
    for uci in p["MovesUCI"][:target_ply]:
        move = chess.Move.from_uci(uci)

        if move not in board.legal_moves:
            raise ValueError(f"Illegal move: {uci}")

        board.push(move)

    solution_move = chess.Move.from_uci(
        p["MovesUCI"][target_ply]
    )

    if solution_move not in board.legal_moves:
        raise ValueError("Detected solution move is illegal.")

    san = board.san(solution_move)

    after = board.copy()
    after.push(solution_move)

except Exception as exc:
    st.error(f"Could not reconstruct this position: {exc}")
    st.stop()

# Puzzle details
st.subheader(f"Puzzle {p['PuzzleId']}")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Rating", p["Rating"])
c2.metric("Fork type", fork["kind"])
c3.metric("Solution move", event["solution_move_number"])
c4.metric(
    "Profitability estimate",
    "Profitable" if fork["is_profitable"] else "Unprofitable"
)

st.markdown(
    f"[Open original Lichess puzzle](https://lichess.org/training/{p['PuzzleId']})"
)

st.write("**Lichess themes:**", ", ".join(p["LichessThemes"]))
st.write("**Detected move:**", san)

# Before and after boards
left, right = st.columns(2)

with left:
    st.subheader("Before the move")
    last = board.peek() if board.move_stack else None

    svg_before = chess.svg.board(
        board,
        lastmove=last,
        coordinates=True,
        size=450,
    )

    components.html(svg_before, height=480, scrolling=False)

with right:
    st.subheader("After the move — detected fork")

    arrows = []

    attacker_square = chess.parse_square(
        fork["attacker_square"]
    )

    for target in fork["targets"]:
        target_square = chess.parse_square(target["square"])

        arrows.append(
            chess.svg.Arrow(attacker_square, target_square)
        )

    svg_after = chess.svg.board(
        after,
        lastmove=solution_move,
        arrows=arrows,
        coordinates=True,
        size=450,
    )

    components.html(svg_after, height=480, scrolling=False)

# Detection details
st.divider()
st.subheader("Detected targets")

for target in fork["targets"]:
    st.write(
        f"**{target['piece'].title()}** on {target['square']} "
        f"| Defenders: {target['defenders']}"
    )

st.write("**Attacking piece:**", fork["attacker_piece"])
st.write("**Attacking square:**", fork["attacker_square"])
st.write("**Stockfish defence:**", fork["best_defense_san"])
st.write("**Estimated material gain:**", fork["estimated_net_gain"])
st.write("**Engine evaluation:**", fork["engine_score_pawns"])
st.write("**Reason:**", fork["reason"])

st.divider()
st.caption(
    f"Showing {labels.index(selected_label) + 1} of {len(samples)} "
    "randomly selected audit examples."
)
