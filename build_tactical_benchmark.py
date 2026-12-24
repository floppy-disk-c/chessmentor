#!/usr/bin/env python3
"""Build a deterministic 150-position tactical-recognition benchmark.

Reads the official Lichess puzzle CSV.ZST, the project's theme mapping, and the
existing evaluation benchmark. Writes a separate JSONL file and a short report.
Does not modify the source dataset, mapping, or existing benchmark.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

try:
    import chess
    import zstandard
except ImportError as exc:
    print(f"Missing dependency: {exc}. Install with: python -m pip install python-chess zstandard")
    raise SystemExit(2)

ROOT = Path(__file__).resolve().parent
DEFAULT_SOURCE = Path("/tmp/chessmentor-benchmark/lichess_db_puzzle.csv.zst")
DEFAULT_MAPPING = ROOT / "data/puzzle_theme_mapping.json"
DEFAULT_EXISTING = ROOT / "data/benchmark/lichess_tactical_benchmark.jsonl"
DEFAULT_OUTPUT = ROOT / "data/benchmark/tactical_recognition_benchmark.jsonl"
DEFAULT_REPORT = ROOT / "data/benchmark/tactical_recognition_benchmark_report.json"

# Prioritize common, useful motifs. The order also makes selection reproducible.
CONCEPT_PRIORITY = [
    "fork", "pin", "skewer", "discovered_attack", "double_check",
    "deflection", "attraction", "removal_of_defender", "clearance",
    "interference", "intermezzo", "hanging_piece", "trapped_piece",
    "sacrifice", "back_rank_mate", "smothered_mate", "anastasia_mate",
    "arabian_mate", "boden_mate", "dovetail_mate", "epaulette_mate",
    "hook_mate", "swallows_tail_mate", "promotion_tactics",
    "underpromotion", "en_passant_tactics", "castling_tactics",
    "x_ray_attack", "zugzwang",
]
# Beginner/intermediate emphasis, while retaining a smaller harder tail.
RATING_BANDS = [(600, 999), (1000, 1299), (1300, 1599), (1600, 1899), (1900, 9999)]
BAND_WEIGHTS = [0.20, 0.30, 0.30, 0.15, 0.05]


def canonical_position(board: chess.Board) -> str:
    """Position identity: placement, turn, castling rights and en-passant square."""
    return " ".join(board.fen().split()[:4])


def read_jsonl_positions(path: Path) -> set[str]:
    positions: set[str] = set()
    if not path.exists():
        print(f"WARNING: existing benchmark not found: {path}", file=sys.stderr)
        return positions
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                for field in ("FEN", "ActualPuzzleFEN"):
                    fen = item.get(field)
                    if fen:
                        try:
                            positions.add(canonical_position(chess.Board(fen)))
                        except ValueError:
                            print(f"WARNING: invalid {field} in existing benchmark line {line_no}")
            except json.JSONDecodeError:
                print(f"WARNING: invalid JSON in existing benchmark line {line_no}")
    return positions


def load_mapping(path: Path) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    by_theme: dict[str, list[dict]] = defaultdict(list)
    by_concept: dict[str, dict] = {}
    for item in data.get("mappings", []):
        theme = item.get("lichess_theme")
        concept = item.get("concept_id")
        if theme and concept and item.get("classification") in ("exact", "partial"):
            by_theme[theme].append(item)
            by_concept.setdefault(concept, item)
    return by_theme, by_concept


def parse_candidate(row: dict[str, str], mapping_by_theme: dict[str, list[dict]],
                    excluded_positions: set[str]) -> dict | None:
    themes = row.get("Themes", "").split()
    mapped = []
    seen_concepts = set()
    for theme in themes:
        for entry in mapping_by_theme.get(theme, []):
            cid = entry["concept_id"]
            if cid not in seen_concepts:
                mapped.append(dict(entry))
                seen_concepts.add(cid)
    if not mapped:
        return None

    try:
        board = chess.Board(row["FEN"])
        moves = row["Moves"].split()
        if len(moves) < 2:
            return None

        # Lichess stores the opponent's first move followed by the puzzle line.
        uci_moves = []
        for token in moves:
            move = chess.Move.from_uci(token)
            if move not in board.legal_moves:
                return None
            uci_moves.append(move)
            board.push(move)

        initial = chess.Board(row["FEN"])
        opponent_move = uci_moves[0]
        initial.push(opponent_move)
        actual_fen = initial.fen()
        position_key = canonical_position(initial)
        if position_key in excluded_positions:
            return None

        san_board = chess.Board(row["FEN"])
        san_moves = []
        for move in uci_moves:
            san_moves.append(san_board.san(move))
            san_board.push(move)

        mapped.sort(key=lambda x: (
            0 if x["classification"] == "exact" else 1,
            CONCEPT_PRIORITY.index(x["concept_id"]) if x["concept_id"] in CONCEPT_PRIORITY else 999,
            x["concept_id"],
        ))
        return {
            "PuzzleId": row["PuzzleId"],
            "FEN": row["FEN"],
            "ActualPuzzleFEN": actual_fen,
            "Moves": " ".join(moves),
            "OpponentMoveUCI": moves[0],
            "OpponentMoveSAN": chess.Board(row["FEN"]).san(opponent_move),
            "SolutionMovesUCI": moves[1:],
            "SolutionMovesSAN": san_moves[1:],
            "Themes": themes,
            "MappedConcepts": mapped,
            "Rating": int(row["Rating"]),
            "RatingDeviation": int(row["RatingDeviation"]),
            "Popularity": int(row["Popularity"]),
            "NbPlays": int(row["NbPlays"]),
            "GameUrl": row.get("GameUrl", ""),
            "OpeningTags": row.get("OpeningTags", ""),
            "DailyDate": row.get("DailyDate", ""),
            "MateLength": [t for t in themes if t.startswith("mateIn")],
            "_position_key": position_key,
        }
    except (ValueError, KeyError, TypeError):
        return None


def band_index(rating: int) -> int:
    for i, (lo, hi) in enumerate(RATING_BANDS):
        if lo <= rating <= hi:
            return i
    return len(RATING_BANDS) - 1


def stable_key(item: dict) -> str:
    return hashlib.sha256(item["PuzzleId"].encode("utf-8")).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--existing", type=Path, default=DEFAULT_EXISTING)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--count", type=int, default=150)
    parser.add_argument("--min-rating", type=int, default=600)
    parser.add_argument("--max-rating", type=int, default=2200)
    args = parser.parse_args()

    for path in (args.source, args.mapping):
        if not path.exists():
            print(f"ERROR: required file not found: {path}", file=sys.stderr)
            return 2

    mapping_by_theme, _ = load_mapping(args.mapping)
    excluded = read_jsonl_positions(args.existing)
    print(f"Loaded {len(mapping_by_theme)} mapped Lichess themes.")
    print(f"Loaded {len(excluded)} canonical positions from existing benchmark.")

    pools: dict[str, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    processed = valid = 0
    with args.source.open("rb") as compressed:
        reader = zstandard.ZstdDecompressor().stream_reader(compressed)
        text_stream = __import__("io").TextIOWrapper(reader, encoding="utf-8", newline="")
        csv_reader = csv.DictReader(text_stream)
        for row in csv_reader:
            processed += 1
            item = parse_candidate(row, mapping_by_theme, excluded)
            if item is None:
                continue
            rating = item["Rating"]
            if not args.min_rating <= rating <= args.max_rating:
                continue
            valid += 1
            b = band_index(rating)
            for mapped in item["MappedConcepts"]:
                cid = mapped["concept_id"]
                pools[cid][b].append(item)

    # Stable ordering within each concept/rating band.
    for concept in pools:
        for band in pools[concept]:
            pools[concept][band].sort(key=stable_key)

    # Allocate a broad rating mix, then round-robin across concepts.
    target_per_band = [round(args.count * w) for w in BAND_WEIGHTS]
    target_per_band[-1] += args.count - sum(target_per_band)
    selected: list[dict] = []
    selected_ids: set[str] = set()
    selected_positions: set[str] = set()
    selected_concepts: Counter = Counter()
    concept_order = [c for c in CONCEPT_PRIORITY if c in pools]
    concept_order += sorted(c for c in pools if c not in concept_order)

    for band, band_target in enumerate(target_per_band):
        # Round-robin ensures no single abundant theme dominates.
        cursors = {c: 0 for c in concept_order}
        made_progress = True
        while sum(1 for x in selected if band_index(x["Rating"]) == band) < band_target and made_progress:
            made_progress = False
            for concept in concept_order:
                if sum(1 for x in selected if band_index(x["Rating"]) == band) >= band_target:
                    break
                candidates = pools[concept][band]
                while cursors[concept] < len(candidates):
                    item = candidates[cursors[concept]]
                    cursors[concept] += 1
                    if item["PuzzleId"] in selected_ids or item["_position_key"] in selected_positions:
                        continue
                    selected.append(item)
                    selected_ids.add(item["PuzzleId"])
                    selected_positions.add(item["_position_key"])
                    selected_concepts[concept] += 1
                    made_progress = True
                    break

    # If a band lacks enough examples, fill from any remaining eligible band.
    if len(selected) < args.count:
        for band in range(len(RATING_BANDS)):
            for concept in concept_order:
                for item in pools[concept][band]:
                    if len(selected) >= args.count:
                        break
                    if item["PuzzleId"] in selected_ids or item["_position_key"] in selected_positions:
                        continue
                    selected.append(item)
                    selected_ids.add(item["PuzzleId"])
                    selected_positions.add(item["_position_key"])
                    selected_concepts[concept] += 1
                if len(selected) >= args.count:
                    break
            if len(selected) >= args.count:
                break

    # Remove internal helper and keep stable, readable order.
    selected.sort(key=lambda x: (x["Rating"], x["PuzzleId"]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as out:
        for item in selected:
            item.pop("_position_key", None)
            out.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    report = {
        "source": str(args.source),
        "processed_source_records": processed,
        "valid_mapped_candidates_in_rating_range": valid,
        "requested_count": args.count,
        "selected_count": len(selected),
        "existing_benchmark_positions_excluded": len(excluded),
        "selected_unique_puzzle_ids": len(selected_ids),
        "selected_unique_positions": len(selected_positions),
        "rating_bands": {
            f"{lo}-{hi}": sum(1 for x in selected if lo <= x["Rating"] <= hi)
            for lo, hi in RATING_BANDS
        },
        "concept_counts": dict(sorted(selected_concepts.items())),
        "concepts_represented": len(selected_concepts),
        "output": str(args.output),
        "selection_notes": [
            "Only exact and partial mappings from puzzle_theme_mapping.json are included.",
            "Exact and partial mapping classifications remain attached to each puzzle.",
            "Canonical puzzle positions are deduplicated and compared against both FEN fields in the existing benchmark.",
            "All UCI moves are checked for legality by python-chess.",
            "Rating selection emphasizes 600-1899, with a small 1900+ sample.",
            "This is a candidate benchmark; motif correctness still requires human review.",
        ],
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n=== Selection complete ===")
    print(f"Processed source records: {processed:,}")
    print(f"Valid mapped candidates in rating range: {valid:,}")
    print(f"Selected puzzles: {len(selected)} / {args.count}")
    print(f"Concepts represented: {len(selected_concepts)}")
    print(f"Benchmark: {args.output}")
    print(f"Report: {args.report}")
    if len(selected) < args.count:
        print("WARNING: fewer than requested puzzles were available.")
    print("\nConcept counts:")
    for concept, count in sorted(selected_concepts.items()):
        print(f"  {concept}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
