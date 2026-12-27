from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import threading

from core.chess_com import ChessComRateLimitError, get_current_rapid_rating
from core.game_import import sync_recent_games
from database import db


_SYNC_TYPES = ("rapid", "games")
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="chess-com-sync")
_lock = threading.Lock()
_active: dict[str, Future] = {}


def automatic_sync_enabled():
    return os.environ.get("CHESSMENTOR_AUTO_SYNC", "true").casefold() not in {
        "0", "false", "no", "off",
    }


def _refresh_interval(sync_type):
    setting = (
        "CHESS_COM_RAPID_REFRESH_SECONDS"
        if sync_type == "rapid"
        else "CHESS_COM_GAMES_REFRESH_SECONDS"
    )
    default = 6 * 60 * 60 if sync_type == "rapid" else 30 * 60
    try:
        return max(60, int(os.environ.get(setting, default)))
    except ValueError as error:
        raise ValueError(f"{setting} must be a positive number of seconds") from error


def _utc_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_due(state, sync_type, now):
    if not state:
        return True
    if state["status"] == "syncing":
        started = _utc_datetime(state.get("last_attempt_at"))
        return not started or now - started >= timedelta(minutes=15)
    next_sync = _utc_datetime(state.get("next_sync_at"))
    if next_sync:
        return now >= next_sync
    last_success = _utc_datetime(state.get("last_successful_sync_at"))
    return (
        last_success is None
        or now - last_success >= timedelta(seconds=_refresh_interval(sync_type))
    )


def _failure_delay(username, sync_type, error):
    state = db.get_chess_com_sync_state(username, sync_type) or {}
    failures = state.get("failure_count", 0) + 1
    if isinstance(error, ChessComRateLimitError) and error.retry_after_seconds is not None:
        return max(error.retry_after_seconds, 60)
    return min(60 * (2 ** min(failures, 10)), 6 * 60 * 60)


def _sync_one(username, sync_type):
    try:
        if sync_type == "rapid":
            rating = get_current_rapid_rating(username)
            db.save_chess_com_rapid_rating(username, rating)
        else:
            sync_recent_games(username)
        next_sync = datetime.now(timezone.utc) + timedelta(
            seconds=_refresh_interval(sync_type)
        )
        db.save_chess_com_sync_state(
            username,
            sync_type,
            status="success",
            next_sync_at=next_sync.isoformat(timespec="seconds"),
            successful=True,
        )
        return {"sync_type": sync_type, "status": "success"}
    except Exception as error:
        retry_at = datetime.now(timezone.utc) + timedelta(
            seconds=_failure_delay(username, sync_type, error)
        )
        db.save_chess_com_sync_state(
            username,
            sync_type,
            status="error",
            next_sync_at=retry_at.isoformat(timespec="seconds"),
            last_error=str(error) or error.__class__.__name__,
        )
        return {
            "sync_type": sync_type,
            "status": "error",
            "error": str(error) or error.__class__.__name__,
        }


def _run_sync(username, sync_types):
    return [_sync_one(username, sync_type) for sync_type in sync_types]


def request_account_sync(username, *, sync_types=None, force=False):
    username = str(username or "").strip()
    if not username:
        return False
    requested_types = tuple(sync_types or _SYNC_TYPES)
    if not requested_types or any(item not in _SYNC_TYPES for item in requested_types):
        raise ValueError("Unsupported Chess.com synchronization type")

    account_key = username.casefold()
    with _lock:
        current = _active.get(account_key)
        if current and not current.done():
            return False
        if current:
            _active.pop(account_key, None)

        now = datetime.now(timezone.utc)
        due_types = []
        for sync_type in requested_types:
            state = db.get_chess_com_sync_state(username, sync_type)
            if state and state["status"] == "syncing":
                attempted = _utc_datetime(state.get("last_attempt_at"))
                if attempted and now - attempted < timedelta(minutes=15):
                    continue
            if force or _is_due(state, sync_type, now):
                due_types.append(sync_type)
        if not due_types:
            return False

        for sync_type in due_types:
            state = db.get_chess_com_sync_state(username, sync_type) or {}
            db.save_chess_com_sync_state(
                username,
                sync_type,
                status="syncing",
                next_sync_at=state.get("next_sync_at"),
            )
        future = _executor.submit(_run_sync, username, tuple(due_types))
        _active[account_key] = future
        return True


def is_syncing(username):
    if not username:
        return False
    with _lock:
        future = _active.get(username.casefold())
        return bool(future and not future.done())


def consume_completed_sync(username):
    if not username:
        return None
    with _lock:
        future = _active.get(username.casefold())
        if not future or not future.done():
            return None
        _active.pop(username.casefold(), None)
    return future.result()


def get_account_sync_status(username):
    return {
        sync_type: db.get_chess_com_sync_state(username, sync_type)
        for sync_type in _SYNC_TYPES
    }
