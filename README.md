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
of source control and logs. Groq receives the supplied position, moves,
evaluations, and verified variations; do not enable cloud use if that data
should remain local. If the provider is unavailable or unconfigured,
ChessMentor uses its existing rule-based explanation.
