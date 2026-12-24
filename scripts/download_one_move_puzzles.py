import csv
import io
import json
import urllib.request
import zstandard
from pathlib import Path

URL = "https://database.lichess.org/lichess_db_puzzle.csv.zst"

OUTPUT = Path("data/benchmark/one_move_tactical_puzzles.jsonl")

# Lichess theme names mapped to ChessMentor concept IDs.
THEMES = {
    "fork": "fork",
    "pin": "pin",
}

MIN_RATING = 600
MAX_RATING = 2200
MIN_POPULARITY = 0

TARGET_PER_CONCEPT = 1000

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

counts = {theme: 0 for theme in THEMES}
total_saved = 0
processed = 0

print("Downloading official Lichess puzzle database...")

request = urllib.request.Request(
    URL,
    headers={"User-Agent": "ChessMentor/1.0"}
)

with urllib.request.urlopen(request, timeout=60) as response:
    decompressor = zstandard.ZstdDecompressor()

    with decompressor.stream_reader(response) as reader:
        text_stream = io.TextIOWrapper(reader, encoding="utf-8")

        csv_reader = csv.DictReader(text_stream)

        with OUTPUT.open("w", encoding="utf-8") as output:
            for row in csv_reader:
                processed += 1

                if processed % 250000 == 0:
                    print(
                        f"Processed {processed:,} | "
                        f"Saved {total_saved:,}"
                    )

                try:
                    moves = row["Moves"].split()
                    rating = int(row["Rating"])
                    popularity = int(row["Popularity"])

                    if len(moves) != 2:
                        continue

                    if not MIN_RATING <= rating <= MAX_RATING:
                        continue

                    if popularity < MIN_POPULARITY:
                        continue

                    lichess_themes = set(row["Themes"].split())

                    matching = [
                        theme for theme in THEMES
                        if theme in lichess_themes
                        and counts[theme] < TARGET_PER_CONCEPT
                    ]

                    if not matching:
                        continue

                    puzzle = {
                        "PuzzleId": row["PuzzleId"],
                        "FEN": row["FEN"],
                        "OpponentMoveUCI": moves[0],
                        "SolutionMoveUCI": moves[1],
                        "Rating": rating,
                        "Popularity": popularity,
                        "NbPlays": int(row["NbPlays"]),
                        "LichessThemes": sorted(lichess_themes),
                        "MappedConcepts": [
                            THEMES[t] for t in matching
                        ],
                        "GameUrl": row["GameUrl"],
                    }

                    output.write(json.dumps(puzzle) + "\n")
                    total_saved += 1

                    for theme in matching:
                        counts[theme] += 1

                except (ValueError, KeyError):
                    continue

                if all(
                    count >= TARGET_PER_CONCEPT
                    for count in counts.values()
                ):
                    print("All concept targets reached.")
                    break

print("\nDOWNLOAD COMPLETE")
print("Processed:", f"{processed:,}")
print("Saved:", total_saved)
print("\nConcept counts:")

for theme, count in counts.items():
    print(f"{theme}: {count}")

print("\nOutput:", OUTPUT)
