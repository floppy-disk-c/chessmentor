import json
import sqlite3

from config import DATABASE_PATH, DATA_DIR

GAME_COLUMNS = (
    "id",
    "chess_com_game_id",
    "username",
    "white_player",
    "black_player",
    "result",
    "pgn",
    "archive_url",
    "played_at",
    "end_time",
    "imported_at",
    "time_control",
    "time_class",
    "rated",
    "white_rating",
    "black_rating",
)


def get_connection():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row

    return connection


def _create_games_table(connection, table_name="games"):
    connection.execute(f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chess_com_game_id TEXT,
            username TEXT COLLATE NOCASE,
            white_player TEXT,
            black_player TEXT,
            result TEXT,
            pgn TEXT,
            archive_url TEXT,
            played_at TEXT,
            end_time INTEGER,
            imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
            time_control TEXT,
            time_class TEXT,
            rated INTEGER,
            white_rating INTEGER,
            black_rating INTEGER,
            UNIQUE(username, chess_com_game_id)
        )
    """)


def _unique_indexes(connection):
    indexes = []
    for index in connection.execute("PRAGMA index_list(games)").fetchall():
        if not index["unique"]:
            continue
        index_name = index["name"].replace('"', '""')
        columns = connection.execute(
            f'PRAGMA index_info("{index_name}")'
        ).fetchall()
        indexes.append(tuple(column["name"] for column in columns))
    return indexes


def _migrate_game_ownership(connection, existing_columns):
    unique_indexes = _unique_indexes(connection)
    has_account_unique = (
        "username",
        "chess_com_game_id",
    ) in unique_indexes
    has_global_game_unique = ("chess_com_game_id",) in unique_indexes
    if has_account_unique and not has_global_game_unique:
        return

    migration_table = "games_account_migration"
    connection.execute(f"DROP TABLE IF EXISTS {migration_table}")
    _create_games_table(connection, migration_table)

    columns = [
        column for column in GAME_COLUMNS
        if column in existing_columns
    ]
    column_sql = ", ".join(columns)
    connection.execute(f"""
        INSERT INTO {migration_table} ({column_sql})
        SELECT {column_sql} FROM games
    """)
    connection.execute("DROP TABLE games")
    connection.execute(
        f"ALTER TABLE {migration_table} RENAME TO games"
    )



def init_database():

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        _create_games_table(connection)

        # Add missing columns to existing databases
        existing_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(games)"
            ).fetchall()
        }

        new_columns = {
            "username": "TEXT COLLATE NOCASE",
            "end_time": "INTEGER",
            "archive_url": "TEXT",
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
                existing_columns.add(column)

        _migrate_game_ownership(connection, existing_columns)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS game_import_progress (
                username TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,
                archive_url TEXT,
                game_id TEXT,
                has_more INTEGER NOT NULL,
                games_loaded INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS game_reviews (
                username TEXT NOT NULL COLLATE NOCASE,
                chess_com_game_id TEXT NOT NULL,
                lessons_json TEXT NOT NULL,
                rating INTEGER,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, chess_com_game_id)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS games_username_end_time_idx
            ON games(username, end_time DESC, id DESC)
        """)

def save_games(games, username):

    username = username.strip()
    if not username:
        raise ValueError("Chess.com username is required to save games")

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
                    archive_url,
                    played_at,
                    end_time,
                    time_control,
                    time_class,
                    rated,
                    white_rating,
                    black_rating
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                game["game_id"],
                username,
                game["white"],
                game["black"],
                game.get("result", "*"),
                game.get("pgn"),
                game.get("archive_url"),
                game.get("date", ""),
                game.get("end_time"),
                game.get("time_control", ""),
                game.get("time_class", ""),
                (
                    None
                    if game.get("rated") is None
                    else int(bool(game["rated"]))
                ),
                game.get("white_rating"),
                game.get("black_rating")
            ))

            if cursor.rowcount:
                imported += 1
            else:
                duplicates += 1
                if game.get("end_time") is not None:
                    connection.execute("""
                        UPDATE games
                        SET end_time = ?
                        WHERE username = ? COLLATE NOCASE
                            AND chess_com_game_id = ?
                            AND end_time IS NULL
                    """, (
                        game["end_time"],
                        username,
                        game["game_id"],
                    ))

    return imported, duplicates


def get_game_count(search=None, username=None):

    if username is not None and not username.strip():
        return 0

    with get_connection() as connection:
        conditions = []
        parameters = []
        if username is not None:
            conditions.append("username = ? COLLATE NOCASE")
            parameters.append(username.strip())
        if search:
            pattern = f"%{search}%"
            conditions.append("""
                (white_player LIKE ? COLLATE NOCASE
                    OR black_player LIKE ? COLLATE NOCASE
                    OR result LIKE ? COLLATE NOCASE
                    OR played_at LIKE ? COLLATE NOCASE)
            """)
            parameters.extend([pattern] * 4)
        query = "SELECT COUNT(*) FROM games"
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        return connection.execute(query, parameters).fetchone()[0]


def get_recent_games(
    limit=10,
    offset=0,
    search=None,
    username=None,
    include_pgn=True,
):

    if username is not None and not username.strip():
        return []

    with get_connection() as connection:
        existing_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(games)"
            ).fetchall()
        }
        selected_columns = [
            "id",
            "chess_com_game_id",
            "white_player",
            "black_player",
            "result",
            "played_at",
        ]
        if include_pgn:
            selected_columns.append("pgn")
        for column in (
            "end_time",
            "archive_url",
            "white_rating",
            "black_rating",
            "rated",
            "username",
            "time_control",
            "time_class",
        ):
            selected_columns.append(
                column if column in existing_columns else f"NULL AS {column}"
            )
        query = (
            f"SELECT {', '.join(selected_columns)} FROM games"
        )
        conditions = []
        parameters = []
        if username is not None:
            conditions.append("username = ? COLLATE NOCASE")
            parameters.append(username.strip())
        if search:
            pattern = f"%{search}%"
            conditions.append("""
                (white_player LIKE ? COLLATE NOCASE
                    OR black_player LIKE ? COLLATE NOCASE
                    OR result LIKE ? COLLATE NOCASE
                    OR played_at LIKE ? COLLATE NOCASE)
            """)
            parameters.extend([pattern] * 4)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        order = (
            "end_time DESC, id DESC"
            if "end_time" in existing_columns
            else "id DESC"
        )
        query += f" ORDER BY {order} LIMIT ? OFFSET ?"
        parameters.extend((limit, offset))
        games = connection.execute(query, parameters).fetchall()

    return games


def get_game_by_id(game_id, username):
    if not username or not username.strip():
        return None

    with get_connection() as connection:
        game = connection.execute("""
            SELECT *
            FROM games
            WHERE id = ? AND username = ? COLLATE NOCASE
        """, (game_id, username.strip())).fetchone()
    return dict(game) if game else None


def get_game_pgn(game_id, username):
    game = get_game_by_id(game_id, username)
    return game.get("pgn") if game else None


def save_game_pgn(game_id, username, pgn):
    if not username or not username.strip():
        raise ValueError("Chess.com username is required to save a PGN")
    if not pgn:
        raise ValueError("PGN content is required")

    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE games
            SET pgn = ?
            WHERE id = ? AND username = ? COLLATE NOCASE AND pgn IS NULL
        """, (pgn, game_id, username.strip()))
        if cursor.rowcount == 0:
            existing = connection.execute("""
                SELECT pgn
                FROM games
                WHERE id = ? AND username = ? COLLATE NOCASE
            """, (game_id, username.strip())).fetchone()
            if existing is None:
                raise ValueError("Selected game does not belong to this account")
            return existing["pgn"]
    return pgn


def save_game_review(username, chess_com_game_id, lessons, rating=None):
    if not username or not username.strip():
        raise ValueError("Chess.com username is required to save a review")
    if not chess_com_game_id:
        raise ValueError("Chess.com game ID is required to save a review")
    lessons_json = json.dumps(lessons)
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO game_reviews (
                username, chess_com_game_id, lessons_json, rating, updated_at
            )
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(username, chess_com_game_id) DO UPDATE SET
                lessons_json = excluded.lessons_json,
                rating = excluded.rating,
                updated_at = CURRENT_TIMESTAMP
        """, (
            username.strip(),
            chess_com_game_id,
            lessons_json,
            rating,
        ))


def get_game_review(username, chess_com_game_id):
    if not username or not username.strip() or not chess_com_game_id:
        return None
    with get_connection() as connection:
        review = connection.execute("""
            SELECT lessons_json, rating, updated_at
            FROM game_reviews
            WHERE username = ? COLLATE NOCASE AND chess_com_game_id = ?
        """, (username.strip(), chess_com_game_id)).fetchone()
    if review is None:
        return None
    return {
        "lessons": json.loads(review["lessons_json"]),
        "rating": review["rating"],
        "updated_at": review["updated_at"],
    }


def get_reviewed_game_ids(username):
    if not username or not username.strip():
        return set()
    with get_connection() as connection:
        games = connection.execute("""
            SELECT games.id
            FROM game_reviews
            JOIN games
                ON games.username = game_reviews.username COLLATE NOCASE
                AND games.chess_com_game_id = game_reviews.chess_com_game_id
            WHERE game_reviews.username = ? COLLATE NOCASE
        """, (username.strip(),)).fetchall()
    return {game["id"] for game in games}


def get_latest_review_rating(username):
    if not username or not username.strip():
        return None
    with get_connection() as connection:
        rating = connection.execute("""
            SELECT rating
            FROM game_reviews
            WHERE username = ? COLLATE NOCASE AND rating IS NOT NULL
            ORDER BY updated_at DESC
            LIMIT 1
        """, (username.strip(),)).fetchone()
    return rating["rating"] if rating else None


def get_latest_game_review(username):
    if not username or not username.strip():
        return None
    with get_connection() as connection:
        review = connection.execute("""
            SELECT game_reviews.chess_com_game_id,
                game_reviews.lessons_json,
                game_reviews.rating,
                game_reviews.updated_at
            FROM game_reviews
            WHERE game_reviews.username = ? COLLATE NOCASE
            ORDER BY game_reviews.updated_at DESC
            LIMIT 1
        """, (username.strip(),)).fetchone()
    if review is None:
        return None
    return {
        "chess_com_game_id": review["chess_com_game_id"],
        "lessons": json.loads(review["lessons_json"]),
        "rating": review["rating"],
        "updated_at": review["updated_at"],
    }


def get_import_progress(username):
    if not username or not username.strip():
        return None

    with get_connection() as connection:
        progress = connection.execute("""
            SELECT username, archive_url, game_id, has_more, games_loaded
            FROM game_import_progress
            WHERE username = ? COLLATE NOCASE
        """, (username.strip(),)).fetchone()

    return dict(progress) if progress else None


def save_import_progress(
    username,
    *,
    archive_url,
    game_id,
    has_more,
    games_loaded,
):
    username = username.strip()
    if not username:
        raise ValueError("Chess.com username is required for import progress")

    with get_connection() as connection:
        connection.execute("""
            INSERT INTO game_import_progress (
                username,
                archive_url,
                game_id,
                has_more,
                games_loaded,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(username) DO UPDATE SET
                archive_url = excluded.archive_url,
                game_id = excluded.game_id,
                has_more = excluded.has_more,
                games_loaded = excluded.games_loaded,
                updated_at = CURRENT_TIMESTAMP
        """, (
            username,
            archive_url,
            game_id,
            int(has_more),
            games_loaded,
        ))