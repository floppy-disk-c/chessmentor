from datetime import datetime, timezone
from copy import deepcopy
from email.utils import parsedate_to_datetime
import json
from pathlib import Path

import requests

from config import DATA_DIR
from database import db


BASE_URL = "https://api.chess.com/pub/player"
ACCOUNT_SETTINGS_PATH = DATA_DIR / "account.json"

ACCOUNT_SESSION_KEYS = (
    "my_games_page",
    "my_games_search",
    "review_game_id",
    "review_game_select",
    "review_mode",
    "review_move_index",
    "analysed_game",
    "analysed_game_username",
    "analysed_game_chess_com_id",
    "game_lessons",
    "analysis_rating",
    "analysis_rating_username",
    "reviewed_game_ids",
    "reviewed_game_ids_by_username",
    "game_import_notice",
    "review_username",
)
class ChessComRateLimitError(requests.HTTPError):
    def __init__(self, retry_after_seconds, response=None):
        self.retry_after_seconds = retry_after_seconds
        super().__init__("Chess.com PubAPI rate limit exceeded", response=response)


def _cache_max_age(cache_control):
    if not cache_control:
        return 0
    for directive in cache_control.split(","):
        key, separator, value = directive.strip().partition("=")
        if key.casefold() == "no-cache":
            return 0
        if key.casefold() == "max-age" and separator:
            try:
                return max(0, int(value.strip('"')))
            except ValueError:
                return 0
    return 0


def _cache_is_fresh(cached, now):
    if cached["max_age"] <= 0 or "no-cache" in (
        cached.get("cache_control") or ""
    ).casefold():
        return False
    try:
        fetched_at = datetime.fromisoformat(cached["fetched_at"])
    except (TypeError, ValueError):
        return False
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    return (now - fetched_at).total_seconds() < cached["max_age"]


def _retry_after_seconds(value):
    if not value:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0, int((retry_at - datetime.now(timezone.utc)).total_seconds()))


def _get_json(url, *, use_cache=True):
    now = datetime.now(timezone.utc)
    cached = db.get_chess_com_api_cache(url)
    if use_cache and cached and _cache_is_fresh(cached, now):
        return deepcopy(cached["payload"])
    headers = {"User-Agent": "ChessMentor/1.0"}
    if cached and cached.get("etag"):
        headers["If-None-Match"] = cached["etag"]
    if cached and cached.get("last_modified"):
        headers["If-Modified-Since"] = cached["last_modified"]
    response = requests.get(
        url,
        headers=headers,
        timeout=30,
    )
    response_headers = getattr(response, "headers", {})
    status_code = getattr(response, "status_code", 200)
    if status_code == 429:
        raise ChessComRateLimitError(
            _retry_after_seconds(response_headers.get("Retry-After")),
            response=response,
        )
    if status_code == 304:
        if cached is None:
            raise ValueError(
                "Chess.com returned 304 without a cached API response"
            )
        cache_control = response_headers.get(
            "Cache-Control", cached.get("cache_control")
        )
        max_age = _cache_max_age(cache_control)
        if "no-store" in (cache_control or "").casefold():
            db.delete_chess_com_api_cache(url)
            return deepcopy(cached["payload"])
        db.save_chess_com_api_cache(
            url,
            etag=response_headers.get("ETag"),
            last_modified=response_headers.get("Last-Modified"),
            cache_control=cache_control,
            max_age=max_age,
        )
        return deepcopy(cached["payload"])
    response.raise_for_status()
    payload = response.json()
    cache_control = response_headers.get("Cache-Control")
    if "no-store" in (cache_control or "").casefold():
        db.delete_chess_com_api_cache(url)
    else:
        db.save_chess_com_api_cache(
            url,
            payload=payload,
            etag=response_headers.get("ETag"),
            last_modified=response_headers.get("Last-Modified"),
            cache_control=cache_control,
            max_age=_cache_max_age(cache_control),
        )
    return payload


def load_account_preference():
    if not ACCOUNT_SETTINGS_PATH.exists():
        return {"username": "", "remember_me": False}

    try:
        preference = json.loads(ACCOUNT_SETTINGS_PATH.read_text())
    except json.JSONDecodeError as error:
        raise ValueError("Saved Chess.com account settings are invalid") from error

    if not isinstance(preference, dict):
        raise ValueError("Saved Chess.com account settings must be an object")

    remember_me = preference.get("remember_me") is True
    username = preference.get("username", "") if remember_me else ""
    if not isinstance(username, str):
        raise ValueError("Saved Chess.com username must be text")
    return {
        "username": username.strip(),
        "remember_me": remember_me and bool(username.strip()),
    }


def restore_active_account(session_state):
    if "active_chess_com_username" not in session_state:
        preference = load_account_preference()
        session_state["active_chess_com_username"] = preference["username"]
        session_state["remember_chess_com_account"] = preference["remember_me"]
    return session_state["active_chess_com_username"]


def get_active_username(session_state):
    return restore_active_account(session_state)


def activate_account(session_state, username, remember_me=False):
    active_username = str(username or "").strip()
    if not active_username:
        raise ValueError("Chess.com username is required")
    previous_username = get_active_username(session_state)

    if previous_username.casefold() != active_username.casefold():
        for key in ACCOUNT_SESSION_KEYS:
            session_state.pop(key, None)

    session_state["active_chess_com_username"] = active_username
    session_state["remember_chess_com_account"] = bool(remember_me)
    if remember_me and active_username:
        ACCOUNT_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = ACCOUNT_SETTINGS_PATH.with_suffix(".tmp")
        temporary_path.write_text(json.dumps({
            "username": active_username,
            "remember_me": True,
        }))
        temporary_path.replace(ACCOUNT_SETTINGS_PATH)
    else:
        ACCOUNT_SETTINGS_PATH.unlink(missing_ok=True)
    return active_username


def get_archives(username, *, use_cache=True):
    url = f"{BASE_URL}/{username}/games/archives"
    return _get_json(url, use_cache=use_cache).get("archives", [])


def fetch_monthly_games(archive_url, *, use_cache=True):
    return _get_json(archive_url, use_cache=use_cache).get("games", [])


def parse_game(game):
    white = game.get("white", {})
    black = game.get("black", {})
    white_result = white.get("result")
    black_result = black.get("result")
    if white_result == "win":
        result = "1-0"
    elif black_result == "win":
        result = "0-1"
    elif (
        white_result in {"draw", "agreed"}
        or black_result in {"draw", "agreed"}
        or white_result in {
            "repetition",
            "stalemate",
            "insufficient",
            "50move",
            "timevsinsufficient",
        }
        or black_result in {
            "repetition",
            "stalemate",
            "insufficient",
            "50move",
            "timevsinsufficient",
        }
    ):
        result = "1/2-1/2"
    else:
        result = "*"

    end_time = game.get("end_time")
    try:
        date = datetime.fromtimestamp(
            int(end_time),
            tz=timezone.utc,
        ).strftime("%Y.%m.%d")
    except (TypeError, ValueError, OSError, OverflowError):
        date = ""

    return {
        "game_id": game.get("url"),
        "white": white.get("username", "Unknown"),
        "black": black.get("username", "Unknown"),
        "result": result,
        "pgn": None,
        "date": date,
        "end_time": end_time,
        "archive_url": game.get("archive_url"),
        "time_control": game.get("time_control", ""),
        "time_class": game.get("time_class", ""),
        "rated": game.get("rated"),
        "white_rating": white.get("rating"),
        "black_rating": black.get("rating"),
    }


def fetch_game_pgn(archive_url, game_id):
    if not archive_url:
        raise ValueError("Selected game has no saved Chess.com archive URL")
    for game in fetch_monthly_games(archive_url):
        if game.get("url") == game_id:
            pgn = game.get("pgn")
            if not pgn:
                raise ValueError(f"Chess.com game {game_id} has no PGN")
            return pgn
    raise ValueError(
        f"Chess.com game {game_id} was not found in its saved archive"
    )


def _game_end_time(game):
    try:
        return int(game.get("end_time"))
    except (TypeError, ValueError):
        return -1


def _newest_first(games):
    return [
        game
        for _, game in sorted(
            enumerate(games),
            key=lambda item: (_game_end_time(item[1]), item[0]),
            reverse=True,
        )
    ]


def fetch_games_page(
    username,
    *,
    cursor=None,
    limit=100,
    time_class="rapid",
    force_refresh=False,
):
    if limit <= 0:
        raise ValueError("Page size must be greater than zero")

    archives = (
        get_archives(username, use_cache=False)
        if force_refresh
        else get_archives(username)
    )
    if not archives:
        return {
            "games": [],
            "cursor": None,
            "has_more": False,
        }

    archive_index = len(archives) - 1
    boundary_game_id = None
    if cursor:
        cursor_archive = cursor.get("archive_url")
        try:
            archive_index = archives.index(cursor_archive)
        except ValueError as error:
            raise ValueError(
                "Saved Chess.com archive cursor is no longer available"
            ) from error
        boundary_game_id = cursor.get("game_id")
        if not boundary_game_id:
            raise ValueError("Saved Chess.com game cursor is incomplete")

    collected = []
    last_cursor = None

    while archive_index >= 0 and len(collected) < limit:
        archive_url = archives[archive_index]
        month_games = (
            fetch_monthly_games(archive_url, use_cache=False)
            if force_refresh
            else fetch_monthly_games(archive_url)
        )
        games = _newest_first(month_games)
        start_index = 0

        if cursor and archive_url == cursor.get("archive_url"):
            boundary_index = next(
                (
                    index for index, game in enumerate(games)
                    if game.get("url") == boundary_game_id
                ),
                None,
            )
            if boundary_index is None:
                raise ValueError(
                    "Saved Chess.com game cursor is not in its archive"
                )
            start_index = boundary_index + 1

        for index in range(start_index, len(games)):
            game = games[index]
            game_id = game.get("url")
            if not game_id:
                raise ValueError("Chess.com archive game is missing its URL")

            last_cursor = {
                "archive_url": archive_url,
                "game_id": game_id,
            }
            if time_class is not None and game.get("time_class") != time_class:
                continue

            game["archive_url"] = archive_url
            parsed = parse_game(game)
            if parsed:
                collected.append(parsed)

            if len(collected) >= limit:
                return {
                    "games": collected,
                    "cursor": last_cursor,
                    "has_more": (
                        index < len(games) - 1
                        or archive_index > 0
                    ),
                }

        archive_index -= 1
        cursor = None

    return {
        "games": collected,
        "cursor": last_cursor,
        "has_more": False,
    }


def fetch_latest_games(username, *, force_refresh=False):
    """Fetch recent archive summaries only; never walk the account history."""
    archives = get_archives(username, use_cache=not force_refresh)
    if not archives:
        return []

    games = []
    for archive_url in archives[-2:]:
        for game in fetch_monthly_games(
            archive_url,
            use_cache=not force_refresh,
        ):
            game["archive_url"] = archive_url
            games.append(parse_game(game))
    return _newest_first(games)


def fetch_all_games(username, limit=100):
    return fetch_games_page(
        username,
        limit=limit,
        time_class=None,
    )["games"]

def get_current_rapid_rating(username):
    url = f"{BASE_URL}/{username}/stats"
    stats = _get_json(url)
    if not isinstance(stats, dict):
        raise ValueError("Chess.com returned invalid player statistics.")
    rapid_data = stats.get("chess_rapid") or {}
    last_game = rapid_data.get("last") or {}
    rating = last_game.get("rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or rating <= 0:
        raise ValueError("Could not find your Rapid rating.")
    return rating