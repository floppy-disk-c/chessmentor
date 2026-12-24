#!/usr/bin/env python3
"""
ChessMentor tactical benchmark annotation assistant.

Run from the ChessMentor repository root:
    python annotate_tactical_benchmark.py

This is deliberately human-in-the-loop. It verifies/replays the chess data and
presents each mapped label for review; it does NOT pretend to infer tactical
truth automatically.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter

try:
    import chess
except ImportError:
    print("Missing dependency: python-chess. Install with: python -m pip install python-chess")
    raise SystemExit(1)

ROOT = Path(__file__).resolve().parent
BENCHMARK = ROOT / "data/benchmark/tactical_recognition_benchmark.jsonl"
KNOWLEDGE = ROOT / "data/tactical_knowledge.json"
OUTPUT = ROOT / "data/benchmark/annotation_validation.json"
REPORT = ROOT / "data/benchmark/annotation_validation_report.md"
STATUSES = ("CONFIRMED", "PARTIAL", "UNCERTAIN", "INCORRECT")


def load_json(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def load_benchmark():
    rows = []
    with BENCHMARK.open(encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on benchmark line {line_no}: {exc}")
    return rows


def concept_definitions():
    raw = load_json(KNOWLEDGE)
    entries = raw if isinstance(raw, list) else raw.get("concepts", [])
    result = {}
    for item in entries:
        if isinstance(item, dict):
            cid = item.get("id") or item.get("concept_id")
            if cid:
                result[cid] = item
    return result


def get_solution(puzzle):
    # The selected benchmark stores the solution separately; fall back to Moves,
    # whose first move is the opponent's setup move.
    moves = puzzle.get("SolutionMovesUCI")
    if moves:
        return moves if isinstance(moves, list) else str(moves).split()
    moves = puzzle.get("Moves", [])
    if isinstance(moves, str):
        moves = moves.split()
    return moves[1:] if len(moves) > 1 else []


def get_concepts(puzzle):
    concepts = puzzle.get("MappedConcepts", [])
    result = []
    for item in concepts:
        if isinstance(item, str):
            result.append(item)
        elif isinstance(item, dict):
            cid = item.get("concept_id") or item.get("id")
            if cid:
                result.append(cid)
    return list(dict.fromkeys(result))


def board_snapshot(board):
    return str(board)


def replay(puzzle):
    fen = puzzle.get("ActualPuzzleFEN")
    if not fen:
        raise ValueError("Missing ActualPuzzleFEN")
    board = chess.Board(fen)
    san_moves, uci_moves, positions = [], [], [board.copy()]
    for token in get_solution(puzzle):
        move = board.parse_uci(str(token))
        san_moves.append(board.san(move))
        uci_moves.append(move.uci())
        board.push(move)
        positions.append(board.copy())
    return board_snapshot(positions[0]), san_moves, uci_moves, positions


def print_puzzle(puzzle, board_text, san_moves, concepts, definitions):
    print("\n" + "=" * 78)
    print(f"Puzzle {puzzle.get('PuzzleId')} | Rating {puzzle.get('Rating')}")
    print("Themes:", ", ".join(puzzle.get("Themes", [])))
    print("\nPosition to solve (after opponent's setup move):")
    print(board_text)
    print("\nSolution line:", " ".join(san_moves) if san_moves else "(none)")
    print("\nMapped concepts:")
    for cid in concepts:
        d = definitions.get(cid, {})
        name = d.get("name", cid)
        definition = d.get("definition", "")
        print(f"  - {cid}: {name}")
        if definition:
            print(f"    Definition: {definition}")


def ask_nonempty(prompt):
    while True:
        value = input(prompt).strip()
        if value:
            return value


def annotate_one(puzzle, cid, definition, existing=None):
    existing = existing or {}
    print("\n" + "-" * 70)
    print(f"ANNOTATE: {cid} — {definition.get('name', cid)}")
    print("Definition:", definition.get("definition", "(No definition found)"))
    print("Choose: [1] CONFIRMED  [2] PARTIAL  [3] UNCERTAIN  [4] INCORRECT")
    print("         [s] skip for now  [q] save and quit")
    choices = {"1": "CONFIRMED", "2": "PARTIAL", "3": "UNCERTAIN", "4": "INCORRECT"}
    while True:
        choice = input("Status: ").strip().lower()
        if choice == "q":
            return "QUIT", None
        if choice == "s":
            return "SKIP", None
        if choice in choices:
            break
        print("Please enter 1, 2, 3, 4, s, or q.")

    status = choices[choice]
    moves = input("Relevant solution move(s) in SAN (Enter if none/unsure): ").strip()
    pieces = input("Relevant piece identities (e.g. White knight, Black queen): ").strip()
    squares = input("Relevant squares (e.g. f7, d5): ").strip()
    explanation = ask_nonempty("Evidence / explanation (required): ")
    return status, {
        "concept_id": cid,
        "status": status,
        "relevant_solution_moves_san": moves,
        "relevant_pieces": pieces,
        "relevant_squares": squares,
        "explanation": explanation,
        "reviewed_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def load_progress():
    if OUTPUT.exists():
        try:
            data = load_json(OUTPUT)
            return {str(x["PuzzleId"]): x for x in data.get("puzzles", [])}
        except Exception:
            print("Warning: existing annotation file could not be read; starting fresh.")
    return {}


def save_progress(records, source_count):
    ordered = sorted(records.values(), key=lambda x: str(x.get("PuzzleId")))
    payload = {
        "schema_version": 1,
        "created_or_updated_utc": datetime.now(timezone.utc).isoformat(),
        "source_benchmark": str(BENCHMARK.relative_to(ROOT)),
        "source_puzzle_count": source_count,
        "completed_puzzle_count": sum(
            1 for x in ordered
            if x.get("annotation_status") == "COMPLETE"
        ),
        "puzzles": ordered,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_report(ordered, source_count)


def write_report(records, source_count):
    counts = Counter()
    per_concept = {}
    invalid = []
    needs_review = []
    legal_count = 0
    for row in records:
        if row.get("position_and_solution_legal"):
            legal_count += 1
        else:
            invalid.append(row.get("PuzzleId"))
        if row.get("annotation_status") != "COMPLETE":
            needs_review.append(row.get("PuzzleId"))
        for item in row.get("concept_validations", []):
            status = item.get("status", "UNREVIEWED")
            counts[status] += 1
            per_concept.setdefault(item["concept_id"], Counter())[status] += 1

    lines = [
        "# ChessMentor Tactical Annotation Validation",
        "",
        f"- Benchmark puzzles: **{source_count}**",
        f"- Puzzles with saved annotation records: **{len(records)}**",
        f"- Puzzles whose positions/solutions replay legally: **{legal_count}**",
        f"- Puzzles needing further annotation: **{len(needs_review)}**",
        f"- Invalid puzzle IDs: {', '.join(map(str, invalid)) if invalid else 'None recorded'}",
        "",
        "## Annotation status totals",
        "",
        "| Status | Count |",
        "|---|---:|",
    ]
    for status in (*STATUSES, "UNREVIEWED"):
        lines.append(f"| {status} | {counts[status]} |")
    lines += ["", "## Per-concept status", "", "| Concept | Confirmed | Partial | Uncertain | Incorrect | Unreviewed |", "|---|---:|---:|---:|---:|---:|"]
    for cid in sorted(per_concept):
        c = per_concept[cid]
        lines.append("| " + cid + " | " + " | ".join(str(c[s]) for s in (*STATUSES, "UNREVIEWED")) + " |")
    lines += ["", "## Puzzle IDs requiring manual review", ""]
    lines.extend(f"- {pid}" for pid in needs_review)
    if not needs_review:
        lines.append("- None.")
    lines += [
        "",
        "> This report counts human-entered judgments only. Legal move replay does not prove that a tactical annotation is correct.",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")


def main():
    if not BENCHMARK.exists() or not KNOWLEDGE.exists():
        print("Run this script from the ChessMentor repository root.")
        print(f"Expected benchmark: {BENCHMARK}")
        print(f"Expected knowledge file: {KNOWLEDGE}")
        raise SystemExit(1)

    puzzles = load_benchmark()
    definitions = concept_definitions()
    records = load_progress()
    print(f"Loaded {len(puzzles)} benchmark puzzles.")
    print(f"Resuming {sum(1 for x in records.values() if x.get('annotation_status') == 'COMPLETE')} completed puzzles.")
    print("This tool assists human annotation; it does not automatically decide tactical truth.")
    print("Progress is saved after every concept. You can quit and resume at any time.")

    for index, puzzle in enumerate(puzzles, 1):
        pid = str(puzzle.get("PuzzleId", f"row-{index}"))
        existing = records.get(pid, {})
        concepts = get_concepts(puzzle)
        validations = {x["concept_id"]: x for x in existing.get("concept_validations", [])}
        if existing.get("annotation_status") == "COMPLETE" and all(c in validations for c in concepts):
            continue

        try:
            board_text, san_moves, uci_moves, positions = replay(puzzle)
            legal = True
            error = None
        except Exception as exc:
            board_text, san_moves, uci_moves = "(Position/solution could not be replayed)", [], []
            legal = False
            error = str(exc)

        print(f"\n[{index}/{len(puzzles)}]")
        print_puzzle(puzzle, board_text, san_moves, concepts, definitions)
        if not legal:
            print("\nINVALID POSITION/SOLUTION:", error)
            records[pid] = {
                "PuzzleId": puzzle.get("PuzzleId"),
                "Rating": puzzle.get("Rating"),
                "Themes": puzzle.get("Themes", []),
                "MappedConcepts": puzzle.get("MappedConcepts", []),
                "position_and_solution_legal": False,
                "validation_error": error,
                "annotation_status": "NEEDS_REVIEW",
                "concept_validations": list(validations.values()),
            }
            save_progress(records, len(puzzles))
            continue

        # Preserve already reviewed concept entries and resume at the first missing one.
        quit_requested = False
        for cid in concepts:
            if cid in validations and validations[cid].get("status") in STATUSES:
                continue
            status, result = annotate_one(puzzle, cid, definitions.get(cid, {}), validations.get(cid))
            if status == "QUIT":
                quit_requested = True
                break
            if status == "SKIP":
                continue
            validations[cid] = result
            records[pid] = {
                "PuzzleId": puzzle.get("PuzzleId"),
                "Rating": puzzle.get("Rating"),
                "FEN": puzzle.get("FEN"),
                "ActualPuzzleFEN": puzzle.get("ActualPuzzleFEN"),
                "Themes": puzzle.get("Themes", []),
                "MappedConcepts": puzzle.get("MappedConcepts", []),
                "solution_moves_san": san_moves,
                "solution_moves_uci": uci_moves,
                "position_and_solution_legal": True,
                "annotation_status": "IN_PROGRESS",
                "concept_validations": list(validations.values()),
            }
            save_progress(records, len(puzzles))

        complete = all(c in validations and validations[c].get("status") in STATUSES for c in concepts)
        records[pid] = {
            "PuzzleId": puzzle.get("PuzzleId"),
            "Rating": puzzle.get("Rating"),
            "FEN": puzzle.get("FEN"),
            "ActualPuzzleFEN": puzzle.get("ActualPuzzleFEN"),
            "Themes": puzzle.get("Themes", []),
            "MappedConcepts": puzzle.get("MappedConcepts", []),
            "solution_moves_san": san_moves,
            "solution_moves_uci": uci_moves,
            "position_and_solution_legal": True,
            "annotation_status": "COMPLETE" if complete else "IN_PROGRESS",
            "concept_validations": list(validations.values()),
        }
        save_progress(records, len(puzzles))
        if quit_requested:
            print("\nSaved. Run the same command later to resume.")
            return

    save_progress(records, len(puzzles))
    print("\nAnnotation pass finished.")
    print(f"Saved JSON: {OUTPUT}")
    print(f"Saved report: {REPORT}")
    print("Check the report: skipped concepts and unreviewed puzzles remain outstanding.")


if __name__ == "__main__":
    main()
