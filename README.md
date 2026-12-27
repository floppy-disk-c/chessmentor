# chessmentor
personal offline chess improvement assistant

## Engine move classification

`core.analyser.analyse_game(pgn_text, depth=18, opening_book=None)` reviews
every mainline move with Stockfish MultiPV=2. Depths below 18 are rejected.
Played moves are scored from the same root position; labels use mover-relative
win-probability loss rather than centipawn loss. Pass a Polyglot book path or
reader to classify positions reached in that book as `Book`.

Use `core.analyser.recheck_blunders(pgn_text, results, depth=24)` to verify
each `Blunder` from an earlier analysis at depth 24.

## Optional LLM explanations

LLM explanations are disabled by default. Enable them with
`CHESSMENTOR_LLM_ENABLED=true`. Ollama remains the default provider:
`CHESSMENTOR_LLM_PROVIDER=ollama`, with optional
`CHESSMENTOR_LLM_URL` and `CHESSMENTOR_LLM_MODEL` settings.

To opt into Groq, set `CHESSMENTOR_LLM_PROVIDER=groq`,
`GROQ_API_KEY` in the server environment, and
`CHESSMENTOR_GROQ_MODEL` to a model available to your account. The API key is
read only from the environment and is not saved by ChessMentor. Keep it out
of source control and logs. Groq receives the complete game packet, including
the PGN, selected moves, and available analysis; do not enable cloud use if
that data should remain local. If the provider is unavailable or unconfigured,
ChessMentor uses its existing rule-based explanation.

Game Review creates a validated, game-level JSON packet after Stockfish
analysis and saves it under `data/review_packets/`. When Groq is enabled, one
request is made for the selected moves in that game. The raw provider response
is saved under `data/review_responses/` before parsing; explanations are
matched by move ID and sorted by game ply. These generated files are ignored by
Git. Existing saved reviews are reused; **Re-analyze Game** creates a fresh
packet and response.

## Puzzle Training

Use **Puzzle Training** to import the official
[Lichess puzzle database](https://database.lichess.org/#puzzles) directly, or
point the importer at an existing `.csv.zst` file. The download and CSV import
are streamed; import checkpoints and puzzle records are stored in the existing
SQLite database, and repeated imports are deduplicated by PuzzleId. Puzzle
training works offline after import. Only positions and complete UCI sequences
that pass local `python-chess` validation are made available.

The original Lichess rating, rating deviation, popularity, play count, themes,
and game URL are retained. The official sequence's first move is played
automatically before the user is asked to solve. One-move practice is a
separate filtered collection containing exactly two original UCI moves. The
dataset provides no authored solution explanations, so ChessMentor does not
invent them from theme tags. The initial internal difficulty target is the
current Chess.com Rapid rating plus 200; later changes are gradual and kept
separate from that external rating.

## Opening Academy

Opening Academy has no bundled opening repertoire. Import an individual
public Lichess Study (or all of its chapters) from its study URL/ID, or select
an exported PGN. The importer requests comments and variations from Lichess
and retains the PGN, source link, study/chapter names, author when provided,
annotations, and alternative branches. A user-provided author can be recorded
when the PGN does not identify one.

Public accessibility is not redistribution permission. Imports default to
local personal use; ChessMentor does not package or redistribute study
annotations. Review an imported study's authorship, accuracy, and permissions
before adding it to the personal curriculum. Reviewed studies can be grouped
into a curriculum: identical move sequences are recognized together while
every source remains attributed, and conflicting branches are retained
separately.
Theory and practice progress, attempts, and configurable long-term mastery
criteria are stored locally in SQLite.
