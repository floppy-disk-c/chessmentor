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
                imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
                time_control TEXT,
                time_class TEXT,
                rated INTEGER,
                white_rating INTEGER,
                black_rating INTEGER
            )
        """)

        # Add missing columns to existing databases
        existing_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(games)"
            ).fetchall()
        }

        new_columns = {
            "time_control": "TEXT",
            "time_class": "TEXT",
            "rated": "INTEGER",
            "white_rating": "INTEGER",
            "black_rating": "INTEGER"
        }

        for column, data_type in new_columns.items():

            if column not in existing_columns:

                connection.execute(
                    f"ALTER TABLE games ADD COLUMN {column} {data_type}"
                )


def save_games(games, username):

    imported = 0
    duplicates = 0

    with get_connection() as connection:

        for game in games:

            cursor = connection.execute("""
                INSERT OR IGNORE INTO games (
                    chess_com_game_id,
                    username,
                    white_player,
                    black_player,
                    result,
                    pgn,
                    played_at,
                    time_control,
                    time_class,
                    rated,
                    white_rating,
                    black_rating
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                game["game_id"],
                username,
                game["white"],
                game["black"],
                game["result"],
                game["pgn"],
                game["date"],
                game["time_control"],
                game["time_class"],
                int(game["rated"]),
                game["white_rating"],
                game["black_rating"]
            ))

            if cursor.rowcount:
                imported += 1
            else:
                duplicates += 1

    return imported, duplicates


def get_game_count(search=None):

    with get_connection() as connection:
        if search:
            pattern = f"%{search}%"
            return connection.execute("""
                SELECT COUNT(*)
                FROM games
                WHERE white_player LIKE ? COLLATE NOCASE
                    OR black_player LIKE ? COLLATE NOCASE
                    OR result LIKE ? COLLATE NOCASE
                    OR played_at LIKE ? COLLATE NOCASE
            """, (pattern, pattern, pattern, pattern)).fetchone()[0]

        return connection.execute("SELECT COUNT(*) FROM games").fetchone()[0]


def get_recent_games(limit=10, offset=0, search=None):

    with get_connection() as connection:
        query = """
            SELECT
                id,
                chess_com_game_id,
                white_player,
                black_player,
                result,
                pgn,
                played_at,
                white_rating,
                black_rating,
                username,
                time_control,
                time_class
            FROM games
        """
        parameters = []
        if search:
            pattern = f"%{search}%"
            query += """
                WHERE white_player LIKE ? COLLATE NOCASE
                    OR black_player LIKE ? COLLATE NOCASE
                    OR result LIKE ? COLLATE NOCASE
                    OR played_at LIKE ? COLLATE NOCASE
            """
            parameters.extend([pattern] * 4)
        query += " ORDER BY id DESC LIMIT ? OFFSET ?"
        parameters.extend((limit, offset))
        games = connection.execute(query, parameters).fetchall()

    return games