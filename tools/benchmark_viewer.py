import json
import os
import tempfile
from pathlib import Path

import chess
import chess.svg
import streamlit as st
import streamlit.components.v1 as components


ROOT = Path(__file__).resolve().parent.parent
BENCHMARK_PATH = ROOT / "data/benchmark/tactical_recognition_benchmark.jsonl"
ANNOTATIONS_PATH = ROOT / "data/benchmark/annotation_validation.json"
REVIEW_PATH = ROOT / "data/benchmark/human_review.json"

st.set_page_config(
    page_title="Tactical Benchmark Reviewer",
    page_icon="♟",
    layout="wide",
)

st.title("♟ Tactical Benchmark Reviewer")
st.caption("Visually inspect puzzle solutions and validate tactical annotations.")


# -------------------- DATA LOADING --------------------

@st.cache_data
def load_benchmark():
    puzzles = []
    with open(BENCHMARK_PATH, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                puzzles.append(json.loads(line))
    return puzzles


@st.cache_data
def load_annotations():
    with open(ANNOTATIONS_PATH, encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        if "annotations" in data:
            data = data["annotations"]
        else:
            data = list(data.values())

    return {item["PuzzleId"]: item for item in data}


def load_reviews():
    if not REVIEW_PATH.exists():
        return {}

    with open(REVIEW_PATH, encoding="utf-8") as f:
        return json.load(f)


def atomic_save(data):
    REVIEW_PATH.parent.mkdir(parents=True, exist_ok=True)

    fd, temp_path = tempfile.mkstemp(
        dir=REVIEW_PATH.parent,
        prefix="human_review_",
        suffix=".tmp",
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())

        os.replace(temp_path, REVIEW_PATH)

    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


try:
    puzzles = load_benchmark()
    annotations = load_annotations()
    reviews = load_reviews()
except Exception as e:
    st.error(f"Could not load benchmark files: {e}")
    st.stop()


if not puzzles:
    st.error("No benchmark puzzles found.")
    st.stop()


# -------------------- SESSION STATE --------------------

if "puzzle_index" not in st.session_state:
    st.session_state.puzzle_index = 0

if "move_index" not in st.session_state:
    st.session_state.move_index = 0

if "show_solution" not in st.session_state:
    st.session_state.show_solution = False


# -------------------- HELPERS --------------------

def get_puzzle_position(puzzle, move_index):
    board = chess.Board(puzzle["ActualPuzzleFEN"])
    moves = puzzle.get("SolutionMovesUCI", [])

    for uci in moves[:move_index]:
        move = chess.Move.from_uci(uci)

        if move not in board.legal_moves:
            raise ValueError(f"Illegal solution move: {uci}")

        board.push(move)

    return board


def get_board_svg(board, last_move=None):
    return chess.svg.board(
        board,
        lastmove=last_move,
        coordinates=True,
        size=500,
    )


def get_review_key(puzzle_id, concept_id):
    return f"{puzzle_id}::{concept_id}"


# -------------------- PUZZLE SELECTION --------------------

puzzle_ids = [p["PuzzleId"] for p in puzzles]

with st.sidebar:
    st.header("Navigation")

    selected_id = st.selectbox(
        "Select puzzle",
        puzzle_ids,
        index=st.session_state.puzzle_index,
    )

    selected_index = puzzle_ids.index(selected_id)

    if selected_index != st.session_state.puzzle_index:
        st.session_state.puzzle_index = selected_index
        st.session_state.move_index = 0
        st.session_state.show_solution = False
        st.rerun()

    st.divider()

    statuses = ["ALL", "CONFIRMED", "INCORRECT", "PARTIAL", "UNCERTAIN"]

    status_filter = st.selectbox(
        "Filter by original annotation status",
        statuses,
    )

    concept_options = sorted({
        c["concept_id"]
        for a in annotations.values()
        for c in a.get("concept_validations", [])
    })

    concept_filter = st.selectbox(
        "Filter by concept",
        ["ALL"] + concept_options,
    )

    st.divider()

    st.write(f"**Puzzles:** {len(puzzles)}")
    st.write(f"**Annotations:** {sum(len(a.get('concept_validations', [])) for a in annotations.values())}")

puzzle = puzzles[st.session_state.puzzle_index]
puzzle_id = puzzle["PuzzleId"]
annotation = annotations.get(puzzle_id, {})

concepts = annotation.get("concept_validations", [])

# Apply filters to the displayed annotation list.
visible_concepts = []

for concept in concepts:
    if status_filter != "ALL" and concept.get("status") != status_filter:
        continue

    if concept_filter != "ALL" and concept.get("concept_id") != concept_filter:
        continue

    visible_concepts.append(concept)


# -------------------- PUZZLE INFORMATION --------------------

st.subheader(f"Puzzle {puzzle_id}")

info1, info2, info3 = st.columns(3)

info1.metric("Rating", puzzle.get("Rating", "Unknown"))
info2.metric("Solution moves", len(puzzle.get("SolutionMovesUCI", [])))
info3.metric("Original themes", len(puzzle.get("Themes", [])))

st.caption("Lichess themes: " + ", ".join(puzzle.get("Themes", [])))


# -------------------- BOARD AND SOLUTION --------------------

left, right = st.columns([1, 1.25])

with left:
    st.subheader("Chessboard")

    show_previous = st.checkbox(
        "Show position before opponent's move",
        value=False,
    )

    if show_previous:
        board = chess.Board(puzzle["FEN"])

        opponent_uci = puzzle.get("OpponentMoveUCI")

        if opponent_uci:
            opponent_move = chess.Move.from_uci(opponent_uci)

            if opponent_move in board.legal_moves:
                board.push(opponent_move)
            else:
                st.error("The opponent move is illegal in the original FEN.")
                st.stop()

        board.pop() if board.move_stack else None
        board = chess.Board(puzzle["FEN"])

    else:
        try:
            board = get_puzzle_position(
                puzzle,
                st.session_state.move_index,
            )
        except Exception as e:
            st.error(f"Could not replay solution: {e}")
            st.stop()

    # If showing the pre-opponent position, show that position.
    if show_previous:
        board = chess.Board(puzzle["FEN"])

    svg = get_board_svg(board)

    components.html(svg, height=530)

    st.write(
        "**Turn:**",
        "White" if board.turn == chess.WHITE else "Black",
    )

    st.divider()

    move_count = len(puzzle.get("SolutionMovesUCI", []))
    current = st.session_state.move_index

    c1, c2, c3 = st.columns(3)

    with c1:
        if st.button("◀ Previous", use_container_width=True):
            st.session_state.move_index = max(0, current - 1)
            st.rerun()

    with c2:
        if st.button("Next ▶", use_container_width=True):
            st.session_state.move_index = min(move_count, current + 1)
            st.rerun()

    with c3:
        if st.button("Reset", use_container_width=True):
            st.session_state.move_index = 0
            st.rerun()

    st.progress(
        current / move_count if move_count else 0,
        text=f"Solution progress: {current}/{move_count} moves",
    )

    # Generate a readable SAN solution list.
    solution_board = chess.Board(puzzle["ActualPuzzleFEN"])
    san_moves = []

    for uci in puzzle.get("SolutionMovesUCI", []):
        move = chess.Move.from_uci(uci)
        san_moves.append(solution_board.san(move))
        solution_board.push(move)

    st.markdown("**Complete solution**")

    if san_moves:
        st.code(" → ".join(san_moves), language=None)
    else:
        st.info("No solution moves available.")


# -------------------- ANNOTATION DISPLAY --------------------

with right:
    st.subheader("Claude's annotations")

    if not visible_concepts:
        st.info("No annotations match the selected filters.")

    for concept in visible_concepts:
        concept_id = concept["concept_id"]
        key = get_review_key(puzzle_id, concept_id)

        existing = reviews.get(key, {})

        with st.container(border=True):
            st.markdown(f"### {concept_id.replace('_', ' ').title()}")

            status = concept.get("status", "UNKNOWN")
            primary = concept.get("is_primary_motif", False)

            st.write(f"**Original status:** {status}")
            st.write(f"**Original primary motif:** {'Yes' if primary else 'No'}")

            st.write("**Annotated moves:**")
            st.write(", ".join(concept.get("solution_moves_san", [])) or "None")

            st.write("**Relevant pieces:**")
            st.write(", ".join(concept.get("relevant_pieces", [])) or "Not specified")

            st.write("**Relevant squares:**")
            st.write(", ".join(concept.get("relevant_squares", [])) or "Not specified")

            st.write("**Claude's evidence:**")
            st.info(concept.get("evidence", "No evidence supplied."))

            st.divider()

            st.write("**Your decision**")

            decision_options = [
                "NOT_REVIEWED",
                "KEEP",
                "REMOVE",
                "RECLASSIFY",
                "NEEDS_HUMAN_REVIEW",
            ]

            old_decision = existing.get("decision", "NOT_REVIEWED")

            decision = st.selectbox(
                "Decision",
                decision_options,
                index=decision_options.index(old_decision)
                if old_decision in decision_options else 0,
                key=f"decision_{key}",
            )

            is_primary = st.checkbox(
                "This is a primary motif",
                value=existing.get("human_is_primary", primary),
                key=f"primary_{key}",
            )

            replacement = ""

            if decision == "RECLASSIFY":
                replacement = st.selectbox(
                    "Correct concept",
                    concept_options,
                    key=f"replacement_{key}",
                )

            notes = st.text_area(
                "Your explanation / correction",
                value=existing.get("notes", ""),
                key=f"notes_{key}",
                height=90,
            )

            if st.button(
                "Save decision",
                key=f"save_{key}",
                type="primary",
            ):
                reviews[key] = {
                    "PuzzleId": puzzle_id,
                    "original_concept_id": concept_id,
                    "original_status": status,
                    "decision": decision,
                    "human_is_primary": is_primary,
                    "replacement_concept_id": replacement,
                    "notes": notes,
                }

                try:
                    atomic_save(reviews)
                    st.success("Decision saved.")
                except Exception as e:
                    st.error(f"Could not save decision: {e}")


# -------------------- OVERALL PROGRESS --------------------

st.divider()

total_annotations = sum(
    len(a.get("concept_validations", []))
    for a in annotations.values()
)

reviewed_annotations = sum(
    1 for value in reviews.values()
    if value.get("decision", "NOT_REVIEWED") != "NOT_REVIEWED"
)

st.subheader("Review progress")

st.progress(
    reviewed_annotations / total_annotations if total_annotations else 0,
    text=f"{reviewed_annotations}/{total_annotations} annotations reviewed",
)

st.caption(f"Human decisions are saved in: {REVIEW_PATH.relative_to(ROOT)}")
