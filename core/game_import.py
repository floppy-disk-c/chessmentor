from core.chess_com import fetch_games_page
from core.chess_com import fetch_latest_games
from database.db import (
    get_game_count,
    get_import_progress,
    save_game_sync_state,
    save_games,
    save_import_progress,
)

GAMES_PER_PAGE = 100


def _import_page(username, page):
    imported, duplicates = save_games(page["games"], username)
    loaded_this_page = len(page["games"])
    loaded_total = get_game_count(username=username)
    cursor = page["cursor"] or {}
    save_import_progress(
        username,
        archive_url=cursor.get("archive_url"),
        game_id=cursor.get("game_id"),
        has_more=page["has_more"],
        games_loaded=loaded_total,
    )
    return {
        "status": "loaded",
        "imported": imported,
        "duplicates": duplicates,
        "loaded_this_page": loaded_this_page,
        "games_loaded": loaded_total,
        "has_more": page["has_more"],
    }


def import_recent_games(username, *, force_refresh=False):
    progress = get_import_progress(username)
    if progress is not None:
        status = "already_loaded" if progress["has_more"] else "complete"
        return {
            "status": status,
            "imported": 0,
            "duplicates": 0,
            "loaded_this_page": 0,
            "games_loaded": progress["games_loaded"],
            "has_more": bool(progress["has_more"]),
        }

    page = fetch_games_page(
        username,
        limit=GAMES_PER_PAGE,
        time_class=None,
        force_refresh=force_refresh,
    )
    result = _import_page(username, page)
    save_game_sync_state(username)
    return result


def sync_recent_games(username):
    """Update recent archive data without walking older account history."""
    progress = get_import_progress(username)
    if progress is None:
        return import_recent_games(username, force_refresh=True)

    games = fetch_latest_games(username, force_refresh=True)
    imported, duplicates = save_games(
        games,
        username,
        update_existing=True,
    )
    save_game_sync_state(username)
    loaded_total = get_game_count(username=username)
    save_import_progress(
        username,
        archive_url=progress["archive_url"],
        game_id=progress["game_id"],
        has_more=progress["has_more"],
        games_loaded=loaded_total,
    )
    return {
        "status": "synced",
        "imported": imported,
        "duplicates": duplicates,
        "loaded_this_page": len(games),
        "games_loaded": loaded_total,
        "has_more": bool(progress["has_more"]),
    }


def load_more_games(username):
    progress = get_import_progress(username)
    if progress is None:
        return import_recent_games(username)

    if not progress["has_more"]:
        return {
            "status": "complete",
            "imported": 0,
            "duplicates": 0,
            "loaded_this_page": 0,
            "games_loaded": progress["games_loaded"],
            "has_more": False,
        }

    page = fetch_games_page(
        username,
        cursor={
            "archive_url": progress["archive_url"],
            "game_id": progress["game_id"],
        },
        limit=GAMES_PER_PAGE,
        time_class=None,
    )
    return _import_page(username, page)


def import_status_message(result):
    if result["status"] == "synced":
        return (
            f"Checked the latest game archives: {result['imported']} new games, "
            f"{result['duplicates']} already in your library. "
            f"{result['games_loaded']} games saved."
        )
    if result["status"] == "already_loaded":
        return (
            f"{result['games_loaded']} games are already loaded for this "
            "account. Use Load More Games to continue."
        )
    if result["status"] == "complete":
        return (
            f"All available games have been loaded "
            f"({result['games_loaded']} total)."
        )
    if result["loaded_this_page"] == 0:
        return (
            "No older games remain. "
            f"{result['games_loaded']} games are loaded."
        )
    return (
        f"Loaded {result['loaded_this_page']} games "
        f"({result['imported']} new, {result['duplicates']} already "
        f"imported). {result['games_loaded']} games loaded for this account."
    )
