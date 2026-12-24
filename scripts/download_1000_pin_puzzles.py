import csv
import io
import json
import random
import urllib.request

import zstandard

from pathlib import Path

URL = "https://database.lichess.org/lichess_db_puzzle.csv.zst"
OUTPUT = Path("data/benchmark/lichess_pin_1000.jsonl")

TARGET = 1000
SEED = 20261223

rng = random.Random(SEED)
reservoir = []

processed = 0
pin_candidates = 0

print("Downloading official Lichess database...")
print("Selecting puzzles tagged with pin.")
print("All solution lengths included.")

request = urllib.request.Request(
    URL,
    headers={"User-Agent": "ChessMentor/1.0"}
)

with urllib.request.urlopen(request, timeout=60) as response:
    decompressor = zstandard.ZstdDecompressor()

    with decompressor.stream_reader(response) as reader:
        text_stream = io.TextIOWrapper(reader, encoding="utf-8")
        reader_csv = csv.DictReader(text_stream)

        for row in reader_csv:
            processed += 1

            if processed % 500000 == 0:
                print(
                    f"Processed: {processed:,} | "
                    f"Pin candidates: {pin_candidates:,} | "
                    f"Selected: {len(reservoir)}"
                )

            themes = row["Themes"].split()

            if "pin" not in themes:
                continue

            moves = row["Moves"].split()

            if len(moves) < 2:
                continue

            pin_candidates += 1

            puzzle = {
                "PuzzleId": row["PuzzleId"],
                "FEN": row["FEN"],
                "MovesUCI": moves,
                "OpponentMoveUCI": moves[0],
                "SolutionMovesUCI": moves[1:],
                "Rating": int(row["Rating"]),
                "Popularity": int(row["Popularity"]),
                "NbPlays": int(row["NbPlays"]),
                "LichessThemes": themes,
                "GameUrl": row["GameUrl"],
                "OpeningTags": row.get("OpeningTags", ""),
            }

            if len(reservoir) < TARGET:
                reservoir.append(puzzle)
            else:
                index = rng.randrange(pin_candidates)

                if index < TARGET:
                    reservoir[index] = puzzle

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

with OUTPUT.open("w", encoding="utf-8") as f:
    for puzzle in reservoir:
        f.write(json.dumps(puzzle) + "\n")

print("\nDOWNLOAD COMPLETE")
print("Processed:", f"{processed:,}")
print("Pin candidates:", f"{pin_candidates:,}")
print("Selected:", len(reservoir))
print("Output:", OUTPUT)
print("Random seed:", SEED)
