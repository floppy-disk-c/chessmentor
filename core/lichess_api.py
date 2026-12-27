import os
import re
from io import StringIO

import chess
import chess.pgn
import requests


API_ROOT = "https://lichess.org/api"
USER_AGENT = "ChessMentor/1.0 (Lichess API integration)"
REQUEST_TIMEOUT = (5, 15)


class LichessApiError(RuntimeError):
    pass


class LichessAuthenticationError(LichessApiError):
    pass


class LichessInvalidTokenError(LichessAuthenticationError):
    pass


class LichessPermissionError(LichessAuthenticationError):
    pass


class LichessRateLimitError(LichessApiError):
    pass


class LichessResponseError(LichessApiError):
    pass


def configured_token(username=None, secrets=None):
    """Resolve a configured token without persisting or displaying it."""
    normalized = re.sub(r"[^A-Za-z0-9]", "_", str(username or "")).upper()
    if normalized:
        scoped_token = os.environ.get(f"LICHESS_API_TOKEN_{normalized}")
        if scoped_token:
            return scoped_token.strip()

    settings = {}
    if secrets is not None:
        try:
            settings = secrets.get("lichess", {})
        except Exception:
            settings = {}
    tokens = settings.get("tokens", {}) if hasattr(settings, "get") else {}
    if username and hasattr(tokens, "get"):
        scoped_token = tokens.get(str(username).casefold())
        if scoped_token:
            return str(scoped_token).strip()

    return (
        os.environ.get("LICHESS_API_TOKEN")
        or (settings.get("api_token") if hasattr(settings, "get") else None)
        or ""
    ).strip()


def _request(method, endpoint, token, *, params=None, payload=None):
    if not token:
        raise LichessAuthenticationError(
            "Configure a Lichess API token with puzzle:read permission first."
        )
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    request = requests.get if method == "GET" else requests.post
    try:
        response = request(
            f"{API_ROOT}/{endpoint.lstrip('/')}",
            headers=headers,
            params=params,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException:
        raise LichessApiError(
            "Could not reach Lichess. Check the connection and try again."
        ) from None

    if response.status_code == 401:
        raise LichessInvalidTokenError(
            "Lichess rejected this token. Check that the configured token is valid."
        )
    if response.status_code == 403:
        raise LichessPermissionError(
            "The token is valid but lacks a permission required for this feature."
        )
    if response.status_code == 429:
        raise LichessRateLimitError(
            "Lichess is rate limiting requests. Wait briefly before trying again."
        )
    if response.status_code >= 400:
        raise LichessApiError(
            f"Lichess returned HTTP {response.status_code}. Try again later."
        )
    try:
        return response.json()
    except (ValueError, requests.JSONDecodeError):
        raise LichessResponseError(
            "Lichess returned an unreadable response."
        ) from None


def get_account(token):
    account = _request("GET", "account", token)
    if not isinstance(account, dict):
        raise LichessResponseError("Lichess returned an invalid account profile.")
    username = account.get("username") or account.get("id")
    puzzle_performance = (account.get("perfs") or {}).get("puzzle") or {}
    rating = puzzle_performance.get("rating")
    if not username:
        raise LichessResponseError("Lichess account response has no username.")
    if not isinstance(rating, (int, float)):
        raise LichessResponseError(
            "This Lichess account has no puzzle rating yet. Complete a Lichess "
            "puzzle, then reconnect to read its rating."
        )
    return {
        "username": str(username),
        "puzzle_rating": int(rating),
        "rating_deviation": puzzle_performance.get("rd"),
    }


def validate_token(token):
    """Validate account identity and the minimum puzzle-reading permission."""
    account = get_account(token)
    _request("GET", "puzzle/next", token, params={"difficulty": "normal"})
    return account


def _fen_from_game(game, initial_ply):
    pgn_text = game.get("pgn")
    if not isinstance(pgn_text, str) or not isinstance(initial_ply, int):
        raise LichessResponseError("Puzzle response has no usable starting position.")
    parsed_game = chess.pgn.read_game(StringIO(pgn_text))
    if parsed_game is None or parsed_game.errors:
        raise LichessResponseError("Puzzle response contains invalid game data.")
    board = parsed_game.board()
    for index, move in enumerate(parsed_game.mainline_moves()):
        if index >= initial_ply:
            break
        board.push(move)
    else:
        if initial_ply > board.ply():
            raise LichessResponseError("Puzzle starting ply exceeds its game record.")
    if board.ply() != initial_ply:
        raise LichessResponseError("Puzzle starting ply exceeds its game record.")
    return board.fen()


def parse_next_puzzle(payload):
    if not isinstance(payload, dict):
        raise LichessResponseError("Lichess returned an invalid puzzle response.")
    puzzle = payload.get("puzzle")
    game = payload.get("game")
    if not isinstance(puzzle, dict) or not isinstance(game, dict):
        raise LichessResponseError("Lichess response is missing puzzle or game data.")

    puzzle_id = puzzle.get("id")
    rating = puzzle.get("rating")
    solution = puzzle.get("solution")
    fen = puzzle.get("fen")
    if not isinstance(puzzle_id, str) or not puzzle_id:
        raise LichessResponseError("Puzzle response has no puzzle ID.")
    if not isinstance(rating, int):
        raise LichessResponseError("Puzzle response has no valid rating.")
    if not isinstance(solution, list) or not solution:
        raise LichessResponseError("Puzzle response has no solution line.")
    if not fen:
        fen = _fen_from_game(game, puzzle.get("initialPly"))

    board = chess.Board(fen)
    if not board.is_valid():
        raise LichessResponseError("Puzzle response has an invalid starting position.")
    for uci in solution:
        try:
            move = chess.Move.from_uci(uci)
        except (TypeError, ValueError):
            raise LichessResponseError("Puzzle response has an invalid UCI move.") from None
        if move not in board.legal_moves:
            raise LichessResponseError("Puzzle response contains an illegal solution move.")
        board.push(move)

    game_id = game.get("id")
    return {
        "puzzle_id": puzzle_id,
        "fen": fen,
        "moves": " ".join(solution),
        "solution": list(solution),
        "solution_only": True,
        "rating": rating,
        "themes": " ".join(puzzle.get("themes") or []),
        "game_url": f"https://lichess.org/{game_id}" if game_id else None,
        "source": "lichess_api",
    }


def get_next_puzzle(token, *, difficulty="normal", theme=None):
    if difficulty not in {"easiest", "easier", "normal", "harder", "hardest"}:
        raise ValueError("Unsupported Lichess puzzle difficulty")
    params = {"difficulty": difficulty}
    if theme and theme != "mix":
        params["angle"] = theme
    return parse_next_puzzle(_request("GET", "puzzle/next", token, params=params))


def submit_puzzle_result(token, puzzle_id, solved, *, rated=True):
    response = _request(
        "POST",
        "puzzle/batch/mix",
        token,
        payload={
            "solutions": [{
                "id": puzzle_id,
                "win": bool(solved),
                "rated": bool(rated),
            }],
        },
    )
    rounds = response.get("rounds") or []
    round_result = next(
        (item for item in rounds if item.get("id") == puzzle_id),
        {},
    )
    glicko = response.get("glicko") or {}
    return {
        "rating_diff": round_result.get("ratingDiff"),
        "rating": glicko.get("rating"),
        "deviation": glicko.get("deviation"),
    }