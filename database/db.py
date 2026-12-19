import sqlite3
from config import DATABASE_PATH, DATA_DIR


def get_connection():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_database():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chess_com_game_id TEXT UNIQUE,
                username TEXT,
                white_player TEXT,
                black_player TEXT,
                result TEXT,
                pgn TEXT,
                played_at TEXT,
                imported_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)


def get_game_count():
    with get_connection() as connection:
        result = connection.execute(
            "SELECT COUNT(*) FROM games"
        ).fetchone()
        return result[0]
