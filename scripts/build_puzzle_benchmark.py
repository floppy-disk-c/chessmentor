#!/usr/bin/env python3
import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import chess
import zstandard as zstd


DEFAULT_MAPPING = Path("data/puzzle_theme_mapping.json")
DEFAULT_KNOWLEDGE = Path("data/tactical_knowledge.json")
DEFAULT_OUTPUT = Path("data/benchmark/lichess_tactical_benchmark.jsonl")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build a deterministic tactical-puzzle benchmark from Lichess CSV.ZST.",
    )
    parser.add_argument("dataset", type=Path, help="Official lichess_db_puzzle.csv.zst")
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--knowledge", type=Path, default=DEFAULT_KNOWLEDGE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--target", type=int, default=150)
    parser.add_argument("--min-rating", type=int, default=900)
    parser.add_argument("--max-rating", type=int, default=2600)
    parser.add_argument("--min-popularity", type=int, default=0)
    parser.add_argument("--min-plays", type=int, default=50)
    parser.add_argument("--max-per-theme", type=int, default=20)
    parser.add_argument("--seed", type=str, default="ChessMentor-Lichess-Tactical-Benchmark-v1")
    parser.add_argument("--max-records", type=int, default=500000)
    return parser.parse_args()


def stable_score(row, seed):
    digest = hashlib.sha256(
        f"{seed}|{row['PuzzleId']}|{row['FEN']}|{row['Moves']}".encode()
    ).digest()
    return int.from_bytes(digest[:8], "big")


def parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def validate_puzzle(row):
    puzzle_id = row.get("PuzzleId", "").strip()
    fen = row.get("FEN", "").strip()
    moves_text = row.get("Moves", "").strip()
    if not puzzle_id or not fen or not moves_text:
        return None, "missing_required_field"

    try:
        original_board = chess.Board(fen)
    except ValueError:
        return None, "invalid_fen"
    if not original_board.is_valid():
        return None, "invalid_position"

    uci_moves = moves_text.split()
    if len(uci_moves) < 2:
        return None, "missing_solution_moves"

    board = original_board.copy()
    try:
        opponent_move = chess.Move.from_uci(uci_moves[0])
        if opponent_move not in board.legal_moves:
            return None, "illegal_opponent_move"
        opponent_san = board.san(opponent_move)
        board.push(opponent_move)
        actual_puzzle_fen = board.fen()

        solution_san = []
        solution_from_actual = []
        for uci_move in uci_moves[1:]:
            move = chess.Move.from_uci(uci_move)
            if move not in board.legal_moves:
                return None, "illegal_solution_move"
            san = board.san(move)
            solution_san.append(san)
            solution_from_actual.append(uci_move)
            board.push(move)
    except (TypeError, ValueError):
        return None, "invalid_uci_move"

    original_themes = [
        theme for theme in row.get("Themes", "").split()
        if theme
    ]
    if not original_themes:
        return None, "missing_themes"

    return {
        "PuzzleId": puzzle_id,
        "FEN": fen,
        "ActualPuzzleFEN": actual_puzzle_fen,
        "OpponentMoveUCI": uci_moves[0],
        "OpponentMoveSAN": opponent_san,
        "Moves": row["Moves"].strip(),
        "SolutionMovesUCI": solution_from_actual,
        "SolutionMovesSAN": solution_san,
        "Rating": parse_int(row.get("Rating")),
        "RatingDeviation": parse_int(row.get("RatingDeviation")),
        "Popularity": parse_int(row.get("Popularity")),
        "NbPlays": parse_int(row.get("NbPlays")),
        "Themes": original_themes,
        "GameUrl": row.get("GameUrl", "").strip(),
        "OpeningTags": row.get("OpeningTags", "").strip(),
        "DailyDate": row.get("DailyDate", "").strip(),
    }, None


def load_json(path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def build_mapping(mapping_document):
    if isinstance(mapping_document, dict):
        mappings = mapping_document.get("mappings", [])
    else:
        mappings = mapping_document
    return {
        item["lichess_theme"]: item
        for item in mappings
        if isinstance(item, dict)
        and isinstance(item.get("lichess_theme"), str)
        and isinstance(item.get("concept_id"), str)
    }


def selected_theme_coverage(puzzle, mapping_by_theme):
    return [
        mapping_by_theme[theme]
        for theme in puzzle["Themes"]
        if theme in mapping_by_theme
        and mapping_by_theme[theme].get("classification") in {
            "exact",
            "partial",
        }
    ]


def mapping_coverage_count(puzzle, mapping_by_theme):
    return len({
        item["concept_id"]
        for item in selected_theme_coverage(puzzle, mapping_by_theme)
    })


def main():
    args = parse_args()
    if not args.dataset.is_file():
        print(f"Dataset not found: {args.dataset}", file=sys.stderr)
        return 2
    if args.target < 1:
        print("Target must be positive", file=sys.stderr)
        return 2

    knowledge = load_json(args.knowledge)
    knowledge_ids = {
        item["id"]
        for item in knowledge
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    mapping_document = load_json(args.mapping)
    mapping_by_theme = build_mapping(mapping_document)

    invalid_mapping_refs = sorted({
        item["concept_id"]
        for item in mapping_by_theme.values()
        if item["concept_id"] not in knowledge_ids
        and item["concept_id"] != ""
    })
    if invalid_mapping_refs:
        print(
            "Invalid concept IDs in mapping: "
            + ", ".join(invalid_mapping_refs),
            file=sys.stderr,
        )
        return 2

    rejection_counts = Counter()
    seen_ids = set()
    seen_actual_fens = set()
    candidates = []
    processed = 0

    dctx = zstd.ZstdDecompressor()
    with args.dataset.open("rb") as compressed:
        with dctx.stream_reader(compressed) as reader:
            text_reader = io.TextIOWrapper(
                reader,
                encoding="utf-8",
                newline="",
            )
            dict_reader = csv.DictReader(text_reader)
            required_fields = {
                "PuzzleId",
                "FEN",
                "Moves",
                "Rating",
                "RatingDeviation",
                "Popularity",
                "NbPlays",
                "Themes",
                "GameUrl",
                "OpeningTags",
            }
            if not dict_reader.fieldnames:
                print("Dataset has no CSV header", file=sys.stderr)
                return 2
            missing_fields = sorted(required_fields - set(dict_reader.fieldnames))
            if missing_fields:
                print(
                    "Dataset is missing fields: "
                    + ", ".join(missing_fields),
                    file=sys.stderr,
                )
                return 2

            for row in dict_reader:
                processed += 1
                if args.max_records >= 1 and processed > args.max_records:
                    break
                puzzle_id = row.get("PuzzleId", "").strip()
                if not puzzle_id:
                    rejection_counts["missing_puzzle_id"] += 1
                    continue
                if puzzle_id in seen_ids:
                    rejection_counts["duplicate_puzzle_id"] += 1
                    continue
                seen_ids.add(puzzle_id)

                puzzle, rejection = validate_puzzle(row)
                if rejection:
                    rejection_counts[rejection] += 1
                    continue
                if puzzle["ActualPuzzleFEN"] in seen_actual_fens:
                    rejection_counts["duplicate_actual_position"] += 1
                    continue
                seen_actual_fens.add(puzzle["ActualPuzzleFEN"])

                rating = puzzle["Rating"]
                popularity = puzzle["Popularity"]
                plays = puzzle["NbPlays"]
                if (
                    rating is not None
                    and not args.min_rating <= rating <= args.max_rating
                ):
                    rejection_counts["rating_out_of_range"] += 1
                    continue
                if popularity is not None and popularity < args.min_popularity:
                    rejection_counts["popularity_too_low"] += 1
                    continue
                if plays is not None and plays < args.min_plays:
                    rejection_counts["plays_too_low"] += 1
                    continue
                if mapping_coverage_count(puzzle, mapping_by_theme) == 0:
                    rejection_counts["no_mapped_theme"] += 1
                    continue

                candidate_score = 0
                candidate_score += min(max(popularity or 0, 0), 100)
                candidate_score += min((plays or 0) / 1000, 100)
                candidate_score += 50 * mapping_coverage_count(
                    puzzle,
                    mapping_by_theme,
                )
                candidate_score += stable_score(row, args.seed) % 100

                candidates.append({
                    "puzzle": puzzle,
                    "score": candidate_score,
                    "stable_score": stable_score(row, args.seed),
                })

    candidates.sort(
        key=lambda candidate: (
            -candidate["score"],
            candidate["stable_score"],
            candidate["puzzle"]["PuzzleId"],
        )
    )

    selected = []
    theme_counts = Counter()
    concept_counts = Counter()
    selected_ids = set()

    def candidate_is_theme_available(puzzle):
        return not any(
            theme_counts[theme] >= args.max_per_theme
            for theme in puzzle["Themes"]
        )

    def add_candidate(candidate):
        if len(selected) >= args.target:
            return False
        puzzle = candidate["puzzle"]
        if puzzle["PuzzleId"] in selected_ids:
            return False
        mapped = selected_theme_coverage(puzzle, mapping_by_theme)
        concept_ids = sorted({
            item["concept_id"]
            for item in mapped
        })
        if not candidate_is_theme_available(puzzle):
            return False

        puzzle["MappedConcepts"] = [
            {
                "lichess_theme": item["lichess_theme"],
                "concept_id": item["concept_id"],
                "classification": item["classification"],
                "confidence": item.get("confidence", item["classification"]),
                "rationale": item.get("rationale", ""),
            }
            for item in mapped
        ]
        puzzle["MateLength"] = [
            theme
            for theme in puzzle["Themes"]
            if theme.startswith("mateIn")
        ]
        selected.append(puzzle)
        selected_ids.add(puzzle["PuzzleId"])
        for theme in puzzle["Themes"]:
            theme_counts[theme] += 1
        for concept_id in concept_ids:
            concept_counts[concept_id] += 1
        return True

    # First pass: cover as many mapped concepts as possible.
    for candidate in candidates:
        if len(selected) >= args.target:
            break
        puzzle = candidate["puzzle"]
        concept_ids = {
            item["concept_id"]
            for item in selected_theme_coverage(puzzle, mapping_by_theme)
        }
        if concept_ids - set(concept_counts):
            add_candidate(candidate)

    # Fill the remaining target with the strongest reproducible candidates.
    for candidate in candidates:
        if len(selected) >= args.target:
            break
        add_candidate(candidate)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        for puzzle in sorted(selected, key=lambda item: item["PuzzleId"]):
            handle.write(json.dumps(puzzle, ensure_ascii=False, sort_keys=True))
            handle.write("\n")

    print(f"processed={processed}")
    print(f"valid_candidates={len(candidates)}")
    print(f"selected={len(selected)}")
    print("rejections=" + json.dumps(dict(rejection_counts), sort_keys=True))
    print("theme_counts=" + json.dumps(dict(sorted(theme_counts.items()))))
    print("concept_counts=" + json.dumps(dict(sorted(concept_counts.items()))))
    print(f"output={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
