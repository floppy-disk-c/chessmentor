import json
import math
import os

import requests


GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
PROMPT = """# CHESSMENTOR — GAME ANALYSIS

## SECTION 1: GAME INFORMATION
Event: ChessMentor LLM Benchmark 1
White: White
Black: Black
Result: 1-0
Game: Scholar's Mate

## SECTION 2: COMPLETE PGN

1. e4 e5
2. Bc4 Nc6
3. Qh5 Nf6
4. Qxf7# 1-0

## SECTION 3: STOCKFISH ANALYSIS
Analysis engine: Stockfish
Analysis depth: 18
Analysis source: ChessMentor existing game coaching pipeline

White's moves:

Move | Played move | Classification | Stockfish best

1. | e4 | Best | e4

2. | Bc4 | Good | Nf3

3. | Qh5 | Good | d3

4. | Qxf7# | Great | Qxf7#
Black's moves:

Move | Played move | Classification | Stockfish best

1... | e5 | Best | c5

2... | Nc6 | Excellent | Nf6

3... | Nf6 | Blunder | g6
Additional verified information:

- Qxf7# is the final move and checkmates Black.
- Stockfish identifies Qxf7# as its best move.
- Stockfish classifies 3...Nf6 as a Blunder.
- Stockfish classifies 1...e5 as Best despite listing c5 as its preferred move.
- Stockfish classifies Qxf7# as Great despite it matching the engine's best move.
Numerical evaluations, FENs and principal variations were not included in the supplied analysis output. Do not assume or invent them.

## SECTION 4: EXPLANATION INSTRUCTIONS
Explain the following:

1. Why was 3...Nf6 classified as a Blunder?
2. What tactical idea makes Scholar's Mate possible?
3. How do White's queen and bishop cooperate to deliver checkmate?
4. Why is Qxf7# checkmate?
5. What defensive move could Black have considered instead of 3...Nf6?
6. What general chess lesson should a beginner learn from this game?

## SECTION 5: STRICT ACCURACY REQUIREMENTS
You are a chess teaching assistant, not a chess engine.

Follow these rules:

- Use the supplied PGN as the authoritative game record.
- Do not invent pieces or alter the board position.
- Do not suggest illegal moves.
- Do not invent Stockfish evaluations or principal variations.
- Do not claim that a move is Stockfish's best unless the supplied analysis says so.
- Distinguish between Stockfish's classification and its preferred move.
- Explain tactical ideas using the actual game position.
- If you cannot establish a chess fact confidently, acknowledge the uncertainty.
- Do not merely repeat the move classifications. Teach the underlying chess concepts.
Your objective is to produce accurate, beginner-friendly explanations grounded in the supplied game and engine findings."""


def main():
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    model = os.environ.get("CHESSMENTOR_GROQ_MODEL", "").strip()
    if not api_key:
        raise SystemExit("GROQ_API_KEY is required.")
    if not model:
        raise SystemExit("CHESSMENTOR_GROQ_MODEL is required.")

    try:
        timeout = float(os.environ.get("CHESSMENTOR_LLM_TIMEOUT", "90"))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError
    except ValueError:
        raise SystemExit("CHESSMENTOR_LLM_TIMEOUT must be a positive number.")

    request_body = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "stream": False,
        "temperature": 0.2,
        "max_completion_tokens": 1200,
    }

    print("=== Exact prompt sent ===")
    print(PROMPT)

    response = requests.post(
        GROQ_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json=request_body,
        timeout=timeout,
    )
    print(f"\n=== Raw Groq response (HTTP {response.status_code}) ===")
    print(response.text)
    response.raise_for_status()

    try:
        payload = json.loads(response.text)
    except json.JSONDecodeError as error:
        raise SystemExit("Groq returned a non-JSON response.") from error

    usage = payload.get("usage") if isinstance(payload, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    print("\n=== Token usage ===")
    print(f"Input tokens: {usage.get('prompt_tokens', 'unavailable')}")
    print(f"Output tokens: {usage.get('completion_tokens', 'unavailable')}")
    print(f"Total tokens: {usage.get('total_tokens', 'unavailable')}")


if __name__ == "__main__":
    main()
