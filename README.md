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

## Chess.com synchronization

The active Chess.com account's current Rapid rating and Recent Games are
synchronized automatically when first needed, when their saved refresh window
expires, and periodically while the app remains open. Cached ratings and games
remain visible during refreshes and if Chess.com is unavailable. Recent game
refreshes inspect only the latest archive months; **Load More Games** retains
its separate pagination through older games.

ChessMentor honors PubAPI `Cache-Control`, `ETag`, and `Last-Modified` headers,
including conditional requests and `304 Not Modified`. `429` responses and
network failures retain local data and schedule a retry with backoff. Refresh
windows can be changed with `CHESS_COM_RAPID_REFRESH_SECONDS` (default 21600)
and `CHESS_COM_GAMES_REFRESH_SECONDS` (default 1800), in seconds.

## Puzzle Training

Puzzle Training fetches one fresh puzzle at a time from the official Lichess
`GET /api/puzzle/next` endpoint. It does not download or enumerate the full
puzzle database. Configure a personal Lichess token in `.streamlit/secrets.toml`:

```toml
[lichess]
api_token = "YOUR_TOKEN"
```

Alternatively set `LICHESS_API_TOKEN` in the server environment. The token must
have `puzzle:read`; enable **Update my Lichess puzzle rating** only when the
token also has `puzzle:write`. Per ChessMentor account, tokens may be supplied
in `[lichess.tokens]` using the ChessMentor account name as the key, or through
`LICHESS_API_TOKEN_<USERNAME>`. Tokens are never stored in SQLite. Keep token
values out of source control and logs.

Settings shows whether a token is missing, configured but not validated, or
validated for a connected Lichess account. Use **Validate token and connect
account** to check the account and `puzzle:read` permission. A `puzzle:write`
permission is optional and is only needed for rated puzzle-result submissions.
This personal-token validation is not an OAuth redirect login.

The displayed rating comes from the authenticated Lichess account's puzzle
performance, never from Chess.com Rapid. The default target is that rating with
a +/-100 accepted window. ChessMentor maps the target offset to a supported
Lichess difficulty, checks each returned puzzle's actual rating, and stops
after a bounded number of unsuitable or previously displayed puzzles.
Displayed IDs, puzzle data, local results, marks, and optional submission status
are persisted per ChessMentor account. Rating updates are off by default; when
enabled, completed attempts are submitted as rated results and the rating is
refreshed from Lichess. Existing imported puzzle records and progress remain in
SQLite, but the training page no longer requires a local puzzle collection.

## Opening Academy

Opening Academy seeds five original beginner openings for White and five for
Black on first access. These are starter choices, not a claim that they are
objectively the best openings. Each includes annotated main lines, alternatives,
beginner plans, and practice positions; users can disable any starter
independently in each ChessMentor account.

Use **Add My Own Study** to import an individual public Lichess Study or chapter
from its URL/ID, or select an exported PGN. The importer requests comments and
variations from Lichess and retains the PGN, source link, study/chapter names,
author when provided, annotations, and alternative branches. A user-provided
author can be recorded when the PGN does not identify one.

Public accessibility is not redistribution permission. Imports default to
local personal use; ChessMentor does not package or redistribute study
annotations. Review an imported study's authorship, accuracy, and permissions
before adding it to the personal curriculum. Reviewed studies can be grouped
into a curriculum: identical move sequences are recognized together while
every source remains attributed, and conflicting branches are retained
separately.
Theory and practice progress, attempts, and configurable long-term mastery
criteria are stored locally in SQLite. The study workspace uses a fixed-height
three-panel desktop layout. In repertoire practice, only the selected side is
playable; opposing moves advance automatically from the imported PGN, with the
main line selected by default and documented alternatives available.
