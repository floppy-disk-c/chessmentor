#!/usr/bin/env python3
"""Read-only audit of the first N Lichess puzzle records for ChessMentor.

Reads the compressed CSV.ZST, the existing tactical knowledge/mapping files,
and the existing evaluation benchmark. Writes reports only to a temporary
output directory (default: /tmp/chessmentor-audit). It never edits project data.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import chess
    import zstandard as zstd
except ImportError as exc:  # pragma: no cover - environment-specific
    print(
        f"Missing dependency: {exc}. Install with: python -m pip install python-chess zstandard",
        file=sys.stderr,
    )
    raise SystemExit(2)


RATING_BANDS = (
    ("below_900", None, 900),
    ("900_1299", 900, 1300),
    ("1300_1699", 1300, 1700),
    ("1700_2099", 1700, 2100),
    ("2100_2499", 2100, 2500),
    ("2500_plus", 2500, None),
)


def canonical_position(board: chess.Board) -> str:
    """Stable identity for a position, excluding halfmove/fullmove counters."""
    ep = chess.square_name(board.ep_square) if board.ep_square is not None else "-"
    raw = "|".join((
        board.board_fen(),
        "w" if board.turn else "b",
        board.castling_xfen(),
        ep,
    ))
    # 128-bit digest keeps the large per-theme sets reasonably compact.
    return hashlib.blake2b(raw.encode("ascii"), digest_size=16).hexdigest()


def parse_int(value: Any) -> int | None:
    try:
        if value is None or str(value).strip() == "":
            return None
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def histogram_summary(hist: Counter[int]) -> dict[str, Any] | None:
    total = sum(hist.values())
    if not total:
        return None

    def percentile(p: float) -> int:
        # Linear interpolation is unnecessary for integer frequency tables;
        # use the lower empirical order statistic deterministically.
        rank = int((total - 1) * p)
        seen = 0
        for value in sorted(hist):
            seen += hist[value]
            if seen > rank:
                return int(value)
        return int(max(hist))

    return {
        "count": total,
        "min": int(min(hist)),
        "q1": percentile(0.25),
        "median": percentile(0.50),
        "q3": percentile(0.75),
        "max": int(max(hist)),
        "histogram": {str(k): int(v) for k, v in sorted(hist.items())},
    }


def rating_bands(hist: Counter[int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for name, lo, hi in RATING_BANDS:
        out[name] = sum(
            count for rating, count in hist.items()
            if (lo is None or rating >= lo) and (hi is None or rating < hi)
        )
    return out


@dataclass
class Bucket:
    """Counts unique source PuzzleIds and unique canonical positions."""
    puzzle_count: int = 0
    positions: set[str] = field(default_factory=set)
    ratings: Counter[int] = field(default_factory=Counter)
    popularity: Counter[int] = field(default_factory=Counter)

    def add(self, position: str, rating: int | None, popularity: int | None) -> None:
        # Each source PuzzleId is processed once globally, and callers add at
        # most once per theme/concept/confidence for a given source row.
        self.puzzle_count += 1
        self.positions.add(position)
        if rating is not None:
            self.ratings[rating] += 1
        if popularity is not None:
            self.popularity[popularity] += 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "unique_puzzle_ids": self.puzzle_count,
            "unique_canonical_positions": len(self.positions),
            "rating": histogram_summary(self.ratings),
            "rating_bands": rating_bands(self.ratings),
            "popularity": histogram_summary(self.popularity),
        }


@dataclass
class ConceptBuckets:
    exact_valid: Bucket = field(default_factory=Bucket)
    partial_valid: Bucket = field(default_factory=Bucket)
    exact_eligible: Bucket = field(default_factory=Bucket)
    partial_eligible: Bucket = field(default_factory=Bucket)
    both_valid_puzzles: int = 0
    both_eligible_puzzles: int = 0
    both_valid_positions: set[str] = field(default_factory=set)
    both_eligible_positions: set[str] = field(default_factory=set)
    both_valid_ratings: Counter[int] = field(default_factory=Counter)
    both_valid_popularity: Counter[int] = field(default_factory=Counter)
    both_eligible_ratings: Counter[int] = field(default_factory=Counter)
    both_eligible_popularity: Counter[int] = field(default_factory=Counter)


def load_evaluation_exclusions(path: Path) -> tuple[set[str], set[str], int]:
    puzzle_ids: set[str] = set()
    positions: set[str] = set()
    rows = 0
    if not path.exists():
        raise FileNotFoundError(f"Evaluation benchmark not found: {path}")

    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{line_number}: {exc}") from exc
            rows += 1
            pid = str(row.get("PuzzleId", "")).strip()
            if pid:
                puzzle_ids.add(pid)

            pos_key: str | None = None
            actual_fen = row.get("ActualPuzzleFEN")
            if actual_fen:
                board = chess.Board(str(actual_fen))
                pos_key = canonical_position(board)
            else:
                # Backward-compatible fallback for earlier benchmark records.
                fen = row.get("FEN")
                moves = str(row.get("Moves", "")).split()
                if fen and moves:
                    board = chess.Board(str(fen))
                    first = chess.Move.from_uci(moves[0])
                    if first not in board.legal_moves:
                        raise ValueError(
                            f"Illegal first move for evaluation PuzzleId {pid!r}"
                        )
                    board.push(first)
                    pos_key = canonical_position(board)
            if pos_key:
                positions.add(pos_key)
    return puzzle_ids, positions, rows


def availability_label(count: int) -> str:
    if count <= 0:
        return "no_mapped_source_examples"
    if count < 100:
        return "very_rare"
    if count < 300:
        return "rare"
    if count < 1000:
        return "limited"
    if count < 10000:
        return "moderate"
    return "strong"


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                for key, value in row.items()
            })


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Path to lichess_db_puzzle.csv.zst")
    parser.add_argument("--records", type=int, default=500000, help="Maximum source data rows to inspect (default 500000)")
    parser.add_argument("--mapping", type=Path, default=Path("data/puzzle_theme_mapping.json"))
    parser.add_argument("--knowledge", type=Path, default=Path("data/tactical_knowledge.json"))
    parser.add_argument("--evaluation", type=Path, default=Path("data/benchmark/lichess_tactical_benchmark.jsonl"))
    parser.add_argument("--output-dir", type=Path, default=Path("/tmp/chessmentor-audit"))
    args = parser.parse_args()

    for required in (args.source, args.mapping, args.knowledge, args.evaluation):
        if not required.is_file():
            print(f"Required file not found: {required}", file=sys.stderr)
            return 2
    if args.records <= 0:
        parser.error("--records must be positive")

    mapping_doc = json.loads(args.mapping.read_text(encoding="utf-8"))
    knowledge_doc = json.loads(args.knowledge.read_text(encoding="utf-8"))
    mappings = mapping_doc.get("mappings", [])
    concept_ids = {str(item["id"]) for item in knowledge_doc}

    mapping_by_theme: dict[str, dict[str, Any]] = {}
    invalid_mapping_refs: list[dict[str, str]] = []
    for mapping in mappings:
        theme = str(mapping.get("lichess_theme", "")).strip()
        if not theme:
            continue
        mapping_by_theme[theme] = mapping
        cid = str(mapping.get("concept_id", "") or "")
        if cid and cid not in concept_ids:
            invalid_mapping_refs.append({"theme": theme, "concept_id": cid})

    eval_ids, eval_positions, eval_rows = load_evaluation_exclusions(args.evaluation)

    theme_occurrences: Counter[str] = Counter()
    theme_valid: dict[str, Bucket] = defaultdict(Bucket)
    theme_eligible: dict[str, Bucket] = defaultdict(Bucket)
    concepts: dict[str, ConceptBuckets] = {cid: ConceptBuckets() for cid in sorted(concept_ids)}
    global_valid_positions: set[str] = set()
    global_eligible_positions: set[str] = set()
    seen_ids: set[str] = set()
    rejected: Counter[str] = Counter()

    processed = 0
    valid_complete = 0
    id_overlap = 0
    position_overlap = 0
    both_overlap = 0
    union_overlap = 0
    eligible_valid_puzzles = 0

    with args.source.open("rb") as compressed:
        reader = zstd.ZstdDecompressor().stream_reader(compressed)
        import io
        text_reader = io.TextIOWrapper(reader, encoding="utf-8", newline="")
        csv_reader = csv.DictReader(text_reader)
        for row in csv_reader:
            if processed >= args.records:
                break
            processed += 1
            pid = str(row.get("PuzzleId", "")).strip()
            themes = sorted(set(str(row.get("Themes", "")).split()))
            for theme in themes:
                theme_occurrences[theme] += 1

            if not pid:
                rejected["missing_puzzle_id"] += 1
                continue
            if pid in seen_ids:
                rejected["duplicate_puzzle_id"] += 1
                continue
            seen_ids.add(pid)

            fen = str(row.get("FEN", "")).strip()
            moves = str(row.get("Moves", "")).split()
            if not fen or len(moves) < 2:
                rejected["missing_fen_or_solution_moves"] += 1
                continue

            try:
                board = chess.Board(fen)
                if not board.is_valid():
                    rejected["invalid_fen"] += 1
                    continue
                opponent_move = chess.Move.from_uci(moves[0])
                if opponent_move not in board.legal_moves:
                    rejected["illegal_opponent_first_move"] += 1
                    continue
                board.push(opponent_move)
                actual_position = canonical_position(board)

                solution_legal = True
                for uci in moves[1:]:
                    move = chess.Move.from_uci(uci)
                    if move not in board.legal_moves:
                        solution_legal = False
                        rejected["illegal_solution_move"] += 1
                        break
                    board.push(move)
                if not solution_legal:
                    continue
            except (ValueError, TypeError):
                rejected["invalid_fen_or_uci"] += 1
                continue

            rating = parse_int(row.get("Rating"))
            popularity = parse_int(row.get("Popularity"))
            valid_complete += 1
            global_valid_positions.add(actual_position)

            has_id_overlap = pid in eval_ids
            has_position_overlap = actual_position in eval_positions
            if has_id_overlap:
                id_overlap += 1
            if has_position_overlap:
                position_overlap += 1
            if has_id_overlap and has_position_overlap:
                both_overlap += 1
            if has_id_overlap or has_position_overlap:
                union_overlap += 1
                is_eligible = False
            else:
                is_eligible = True
                eligible_valid_puzzles += 1
                global_eligible_positions.add(actual_position)

            # Per-theme counts are independent. A globally duplicated position
            # still counts once within every theme attached to this puzzle.
            for theme in themes:
                theme_valid[theme].add(actual_position, rating, popularity)
                if is_eligible:
                    theme_eligible[theme].add(actual_position, rating, popularity)

            # Deduplicate multiple mapped themes that point to the same concept
            # and confidence class within this one puzzle.
            row_concepts: dict[str, set[str]] = defaultdict(set)
            for theme in themes:
                mapping = mapping_by_theme.get(theme)
                if not mapping:
                    continue
                cid = str(mapping.get("concept_id", "") or "")
                confidence = str(mapping.get("classification", "")).lower()
                if cid in concepts and confidence in {"exact", "partial"}:
                    row_concepts[cid].add(confidence)

            for cid, classes in row_concepts.items():
                stats = concepts[cid]
                if "exact" in classes:
                    stats.exact_valid.add(actual_position, rating, popularity)
                    if is_eligible:
                        stats.exact_eligible.add(actual_position, rating, popularity)
                if "partial" in classes:
                    stats.partial_valid.add(actual_position, rating, popularity)
                    if is_eligible:
                        stats.partial_eligible.add(actual_position, rating, popularity)
                if classes == {"exact", "partial"}:
                    stats.both_valid_puzzles += 1
                    stats.both_valid_positions.add(actual_position)
                    if rating is not None:
                        stats.both_valid_ratings[rating] += 1
                    if popularity is not None:
                        stats.both_valid_popularity[popularity] += 1
                    if is_eligible:
                        stats.both_eligible_puzzles += 1
                        stats.both_eligible_positions.add(actual_position)
                        if rating is not None:
                            stats.both_eligible_ratings[rating] += 1
                        if popularity is not None:
                            stats.both_eligible_popularity[popularity] += 1

    # Build corrected concept summary. Exact/partial counts overlap, so unions
    # are calculated explicitly rather than added together.
    concept_report: dict[str, Any] = {}
    concept_csv_rows: list[dict[str, Any]] = []
    for cid, stats in concepts.items():
        exact = stats.exact_eligible
        partial = stats.partial_eligible
        exact_positions = exact.positions
        partial_positions = partial.positions
        combined_positions = exact_positions | partial_positions
        exact_count = exact.puzzle_count
        partial_count = partial.puzzle_count
        combined_puzzles = exact_count + partial_count - stats.both_eligible_puzzles

        exact_valid_positions = stats.exact_valid.positions
        partial_valid_positions = stats.partial_valid.positions
        combined_valid_positions = exact_valid_positions | partial_valid_positions
        combined_valid_puzzles = (
            stats.exact_valid.puzzle_count + stats.partial_valid.puzzle_count - stats.both_valid_puzzles
        )

        # Combined distributions use exact + partial - records that belong to
        # both confidence classes, so every PuzzleId is counted only once.
        def subtract_histograms(a: Counter[int], b: Counter[int]) -> Counter[int]:
            result = Counter(a) + Counter()
            for value, count in b.items():
                result[value] -= count
                if result[value] <= 0:
                    result.pop(value, None)
            return result

        combined_valid_rating = subtract_histograms(
            Counter(stats.exact_valid.ratings) + Counter(stats.partial_valid.ratings),
            stats.both_valid_ratings,
        )
        combined_valid_popularity = subtract_histograms(
            Counter(stats.exact_valid.popularity) + Counter(stats.partial_valid.popularity),
            stats.both_valid_popularity,
        )
        combined_eligible_rating = subtract_histograms(
            Counter(exact.ratings) + Counter(partial.ratings),
            stats.both_eligible_ratings,
        )
        combined_eligible_popularity = subtract_histograms(
            Counter(exact.popularity) + Counter(partial.popularity),
            stats.both_eligible_popularity,
        )

        exact_themes = sorted(
            theme for theme, mapping in mapping_by_theme.items()
            if mapping.get("concept_id") == cid and mapping.get("classification") == "exact"
        )
        partial_themes = sorted(
            theme for theme, mapping in mapping_by_theme.items()
            if mapping.get("concept_id") == cid and mapping.get("classification") == "partial"
        )
        available_positions = len(combined_positions)
        entry = {
            "exact_themes": exact_themes,
            "partial_themes": partial_themes,
            "exact_valid_puzzle_ids": stats.exact_valid.puzzle_count,
            "partial_valid_puzzle_ids": stats.partial_valid.puzzle_count,
            "combined_valid_puzzle_ids": combined_valid_puzzles,
            "exact_valid_canonical_positions": len(exact_valid_positions),
            "partial_valid_canonical_positions": len(partial_valid_positions),
            "combined_valid_canonical_positions": len(combined_valid_positions),
            "exact_partial_overlap_valid_puzzle_ids": stats.both_valid_puzzles,
            "same_puzzle_exact_partial_overlap_valid_positions": len(stats.both_valid_positions),
            "exact_partial_position_set_intersection_valid": len(exact_valid_positions & partial_valid_positions),
            "exact_eligible_puzzle_ids": exact_count,
            "partial_eligible_puzzle_ids": partial_count,
            "combined_eligible_puzzle_ids": combined_puzzles,
            "exact_eligible_canonical_positions": len(exact_positions),
            "partial_eligible_canonical_positions": len(partial_positions),
            "combined_eligible_canonical_positions": available_positions,
            "exact_partial_overlap_eligible_puzzle_ids": stats.both_eligible_puzzles,
            "same_puzzle_exact_partial_overlap_eligible_positions": len(stats.both_eligible_positions),
            "exact_partial_position_set_intersection_eligible": len(exact_positions & partial_positions),
            "rating_histogram_valid_exact": rating_bands(stats.exact_valid.ratings),
            "rating_histogram_valid_partial": rating_bands(stats.partial_valid.ratings),
            "rating_histogram_valid_combined": rating_bands(combined_valid_rating),
            "rating_histogram_eligible_exact": rating_bands(exact.ratings),
            "rating_histogram_eligible_partial": rating_bands(partial.ratings),
            "rating_histogram_eligible_combined": rating_bands(combined_eligible_rating),
            "popularity_valid_exact": histogram_summary(stats.exact_valid.popularity),
            "popularity_valid_partial": histogram_summary(stats.partial_valid.popularity),
            "popularity_valid_combined": histogram_summary(combined_valid_popularity),
            "popularity_eligible_exact": histogram_summary(exact.popularity),
            "popularity_eligible_partial": histogram_summary(partial.popularity),
            "popularity_eligible_combined": histogram_summary(combined_eligible_popularity),
            "availability": availability_label(available_positions),
        }
        concept_report[cid] = entry
        concept_csv_rows.append({"concept_id": cid, **entry})

    theme_report: dict[str, Any] = {}
    theme_csv_rows: list[dict[str, Any]] = []
    for theme in sorted(theme_occurrences):
        mapping = mapping_by_theme.get(theme)
        valid_bucket = theme_valid[theme]
        eligible_bucket = theme_eligible[theme]
        entry = {
            "occurrences": theme_occurrences[theme],
            "valid_unique_puzzle_ids": valid_bucket.puzzle_count,
            "valid_unique_canonical_positions": len(valid_bucket.positions),
            "eligible_unique_puzzle_ids": eligible_bucket.puzzle_count,
            "eligible_unique_canonical_positions": len(eligible_bucket.positions),
            "rating_valid": histogram_summary(valid_bucket.ratings),
            "rating_eligible": histogram_summary(eligible_bucket.ratings),
            "rating_bands_eligible": rating_bands(eligible_bucket.ratings),
            "popularity_valid": histogram_summary(valid_bucket.popularity),
            "popularity_eligible": histogram_summary(eligible_bucket.popularity),
            "mapping": None if mapping is None else {
                "concept_id": mapping.get("concept_id", ""),
                "classification": mapping.get("classification", ""),
                "confidence": mapping.get("confidence", ""),
            },
        }
        theme_report[theme] = entry
        theme_csv_rows.append({"theme": theme, **entry})

    report = {
        "source": str(args.source),
        "source_records_requested": args.records,
        "source_records_processed": processed,
        "valid_complete_solutions": valid_complete,
        "unique_puzzle_ids_seen": len(seen_ids),
        "unique_canonical_positions_valid": len(global_valid_positions),
        "eligible_after_evaluation_exclusion_puzzle_ids": eligible_valid_puzzles,
        "eligible_after_evaluation_exclusion_canonical_positions": len(global_eligible_positions),
        "rejected_or_skipped": dict(sorted(rejected.items())),
        "evaluation_benchmark": {
            "jsonl_rows": eval_rows,
            "unique_puzzle_ids": len(eval_ids),
            "unique_canonical_positions": len(eval_positions),
            "source_puzzle_id_overlap": id_overlap,
            "source_canonical_position_overlap": position_overlap,
            "source_both_id_and_position_overlap": both_overlap,
            "source_union_overlap_excluded": union_overlap,
        },
        "invalid_mapping_references": invalid_mapping_refs,
        "theme_distribution": theme_report,
        "concept_availability": concept_report,
        "notes": [
            "Theme occurrence totals overlap because a puzzle can carry multiple themes.",
            "Per-theme canonical position counts are deduplicated independently for each theme.",
            "Per-concept exact/partial counts deduplicate multiple mapped themes within a puzzle.",
            "Evaluation records are excluded when either PuzzleId OR canonical actual position matches.",
            "Position identity includes piece placement, side to move, castling rights and en-passant square; move counters are excluded.",
            "Exact+partial combined puzzle counts and distributions subtract same-puzzle cross-confidence overlap.",
        ],
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    report_path = args.output_dir / "source_distribution_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    write_csv(
        args.output_dir / "theme_distribution.csv",
        theme_csv_rows,
        ["theme", "occurrences", "valid_unique_puzzle_ids", "valid_unique_canonical_positions",
         "eligible_unique_puzzle_ids", "eligible_unique_canonical_positions", "rating_valid", "rating_eligible",
         "rating_bands_eligible", "popularity_valid", "popularity_eligible", "mapping"],
    )
    write_csv(
        args.output_dir / "concept_availability.csv",
        concept_csv_rows,
        ["concept_id", "exact_themes", "partial_themes", "exact_valid_puzzle_ids", "partial_valid_puzzle_ids",
         "combined_valid_puzzle_ids", "exact_valid_canonical_positions", "partial_valid_canonical_positions",
         "combined_valid_canonical_positions", "exact_partial_overlap_valid_puzzle_ids",
         "same_puzzle_exact_partial_overlap_valid_positions", "exact_partial_position_set_intersection_valid",
         "exact_eligible_puzzle_ids", "partial_eligible_puzzle_ids", "combined_eligible_puzzle_ids",
         "exact_eligible_canonical_positions", "partial_eligible_canonical_positions",
         "combined_eligible_canonical_positions", "exact_partial_overlap_eligible_puzzle_ids",
         "same_puzzle_exact_partial_overlap_eligible_positions", "exact_partial_position_set_intersection_eligible",
         "rating_histogram_valid_exact", "rating_histogram_valid_partial", "rating_histogram_valid_combined",
         "rating_histogram_eligible_exact", "rating_histogram_eligible_partial", "rating_histogram_eligible_combined",
         "popularity_valid_exact", "popularity_valid_partial", "popularity_valid_combined",
         "popularity_eligible_exact", "popularity_eligible_partial", "popularity_eligible_combined", "availability"],
    )

    summary_path = args.output_dir / "audit_summary.txt"
    summary_lines = [
        f"Source records processed: {processed:,}",
        f"Valid complete solutions: {valid_complete:,}",
        f"Unique PuzzleIds encountered: {len(seen_ids):,}",
        f"Unique canonical positions (valid source): {len(global_valid_positions):,}",
        f"Evaluation benchmark rows: {eval_rows:,}",
        f"Evaluation overlap by PuzzleId: {id_overlap:,}",
        f"Evaluation overlap by canonical position: {position_overlap:,}",
        f"Evaluation overlap union excluded: {union_overlap:,}",
        f"Eligible puzzles after exclusion: {eligible_valid_puzzles:,}",
        f"Eligible canonical positions: {len(global_eligible_positions):,}",
        f"Concepts with eligible mapped positions: {sum(1 for x in concept_report.values() if x['combined_eligible_canonical_positions']):,}/{len(concept_report)}",
        f"Rejected/skipped: {json.dumps(dict(sorted(rejected.items())), sort_keys=True)}",
    ]
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    zip_path = args.output_dir / "chessmentor_audit_results.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename in ("source_distribution_report.json", "theme_distribution.csv", "concept_availability.csv", "audit_summary.txt"):
            archive.write(args.output_dir / filename, arcname=filename)

    print(f"Processed source records: {processed:,}")
    print(f"Valid complete solutions: {valid_complete:,}")
    print(f"Unique PuzzleIds: {len(seen_ids):,}")
    print(f"Unique canonical positions: {len(global_valid_positions):,}")
    print(f"Evaluation overlap excluded (union): {union_overlap:,}")
    print(f"Eligible puzzle IDs: {eligible_valid_puzzles:,}")
    print(f"Eligible canonical positions: {len(global_eligible_positions):,}")
    print(f"Mapped concepts with eligible positions: {sum(1 for x in concept_report.values() if x['combined_eligible_canonical_positions']):,}/{len(concept_report)}")
    print(f"Report: {report_path}")
    print(f"Theme CSV: {args.output_dir / 'theme_distribution.csv'}")
    print(f"Concept CSV: {args.output_dir / 'concept_availability.csv'}")
    print(f"Combined ZIP: {zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
