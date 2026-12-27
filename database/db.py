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


def _ensure_chess_com_api_cache_table(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS chess_com_api_cache (
            url TEXT NOT NULL PRIMARY KEY,
            payload_json TEXT NOT NULL,
            etag TEXT,
            last_modified TEXT,
            cache_control TEXT,
            max_age INTEGER NOT NULL DEFAULT 0,
            fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)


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
            CREATE TABLE IF NOT EXISTS game_sync_state (
                username TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,
                last_sync_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS chess_com_sync_state (
                username TEXT NOT NULL COLLATE NOCASE,
                sync_type TEXT NOT NULL CHECK (sync_type IN ('rapid', 'games')),
                last_successful_sync_at TEXT,
                last_attempt_at TEXT,
                next_sync_at TEXT,
                status TEXT NOT NULL DEFAULT 'idle',
                last_error TEXT,
                failure_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (username, sync_type)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS chess_com_rapid_ratings (
                username TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,
                rating INTEGER NOT NULL,
                last_successful_sync_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS chess_com_api_cache (
                url TEXT NOT NULL PRIMARY KEY,
                payload_json TEXT NOT NULL,
                etag TEXT,
                last_modified TEXT,
                cache_control TEXT,
                max_age INTEGER NOT NULL DEFAULT 0,
                fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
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
        training_schema = """
            CREATE TABLE IF NOT EXISTS puzzles (
                puzzle_id TEXT PRIMARY KEY,
                fen TEXT NOT NULL,
                moves TEXT NOT NULL,
                rating INTEGER NOT NULL,
                rating_deviation INTEGER,
                popularity INTEGER,
                nb_plays INTEGER,
                themes TEXT NOT NULL,
                game_url TEXT,
                imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                validation_status TEXT NOT NULL,
                available INTEGER NOT NULL DEFAULT 1
            );
            CREATE INDEX IF NOT EXISTS puzzles_rating_idx
                ON puzzles(rating, puzzle_id);
            CREATE INDEX IF NOT EXISTS puzzles_available_idx
                ON puzzles(available, rating);
            CREATE VIEW IF NOT EXISTS one_move_puzzles AS
                SELECT * FROM puzzles
                WHERE length(moves) - length(replace(moves, ' ', '')) = 1;
            CREATE TABLE IF NOT EXISTS puzzle_themes (
                puzzle_id TEXT NOT NULL REFERENCES puzzles(puzzle_id)
                    ON DELETE CASCADE,
                theme TEXT NOT NULL COLLATE NOCASE,
                PRIMARY KEY (puzzle_id, theme)
            );
            CREATE INDEX IF NOT EXISTS puzzle_themes_theme_idx
                ON puzzle_themes(theme COLLATE NOCASE, puzzle_id);
            CREATE TABLE IF NOT EXISTS puzzle_imports (
                source_key TEXT PRIMARY KEY,
                source_path TEXT NOT NULL,
                processed_rows INTEGER NOT NULL DEFAULT 0,
                imported_count INTEGER NOT NULL DEFAULT 0,
                error_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'in_progress',
                last_error TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS puzzle_import_errors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_key TEXT NOT NULL,
                row_number INTEGER NOT NULL,
                puzzle_id TEXT,
                error TEXT NOT NULL,
                logged_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_key, row_number)
            );
            CREATE TABLE IF NOT EXISTS puzzle_sessions (
                username TEXT NOT NULL COLLATE NOCASE,
                session_id TEXT NOT NULL,
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, session_id)
            );
            CREATE TABLE IF NOT EXISTS puzzle_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE,
                session_id TEXT NOT NULL,
                puzzle_id TEXT NOT NULL REFERENCES puzzles(puzzle_id),
                correct INTEGER NOT NULL,
                response_ms INTEGER NOT NULL,
                attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS puzzle_attempts_user_date_idx
                ON puzzle_attempts(username COLLATE NOCASE, attempted_at DESC);
            CREATE INDEX IF NOT EXISTS puzzle_attempts_user_puzzle_idx
                ON puzzle_attempts(username COLLATE NOCASE, puzzle_id);
            CREATE TABLE IF NOT EXISTS puzzle_difficulty (
                username TEXT PRIMARY KEY COLLATE NOCASE,
                rapid_rating INTEGER NOT NULL,
                rating_estimate INTEGER,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS puzzle_preferences (
                username TEXT PRIMARY KEY COLLATE NOCASE,
                theme TEXT,
                one_move_only INTEGER NOT NULL DEFAULT 0,
                show_themes INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS puzzle_difficulty_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE,
                old_rating INTEGER NOT NULL,
                new_rating INTEGER NOT NULL,
                reason TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS puzzle_difficulty_history_user_idx
                ON puzzle_difficulty_history(username COLLATE NOCASE, id DESC);
            CREATE TABLE IF NOT EXISTS opening_studies (
                study_id TEXT PRIMARY KEY,
                opening_name TEXT NOT NULL,
                study_name TEXT NOT NULL,
                author TEXT,
                source_url TEXT NOT NULL,
                license_info TEXT,
                permission_status TEXT NOT NULL DEFAULT 'personal_only',
                source_version TEXT,
                imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS opening_chapters (
                study_id TEXT NOT NULL REFERENCES opening_studies(study_id)
                    ON DELETE CASCADE,
                chapter_id TEXT NOT NULL,
                chapter_name TEXT NOT NULL,
                eco TEXT,
                pgn TEXT NOT NULL,
                PRIMARY KEY (study_id, chapter_id)
            );
            CREATE TABLE IF NOT EXISTS opening_bookmarks (
                username TEXT NOT NULL COLLATE NOCASE,
                study_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                bookmarked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, study_id, chapter_id),
                FOREIGN KEY (study_id, chapter_id)
                    REFERENCES opening_chapters(study_id, chapter_id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS opening_curricula (
                curriculum_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS opening_curriculum_studies (
                curriculum_id TEXT NOT NULL
                    REFERENCES opening_curricula(curriculum_id) ON DELETE CASCADE,
                study_id TEXT NOT NULL
                    REFERENCES opening_studies(study_id) ON DELETE CASCADE,
                PRIMARY KEY (curriculum_id, study_id)
            );
            CREATE TABLE IF NOT EXISTS opening_sessions (
                username TEXT NOT NULL COLLATE NOCASE,
                session_id TEXT NOT NULL,
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, session_id)
            );
            CREATE TABLE IF NOT EXISTS opening_practice_sessions (
                username TEXT NOT NULL COLLATE NOCASE,
                session_id TEXT NOT NULL,
                study_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                side TEXT NOT NULL CHECK (side IN ('white', 'black')),
                mode TEXT NOT NULL CHECK (mode IN ('guided', 'test')),
                node_path_json TEXT NOT NULL,
                fen TEXT NOT NULL,
                completed_positions_json TEXT NOT NULL DEFAULT '[]',
                state_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'active',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, session_id),
                FOREIGN KEY (study_id, chapter_id)
                    REFERENCES opening_chapters(study_id, chapter_id)
                    ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS opening_theory_progress (
                username TEXT NOT NULL COLLATE NOCASE,
                study_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                variation_key TEXT NOT NULL,
                completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, study_id, chapter_id, variation_key),
                FOREIGN KEY (study_id, chapter_id)
                    REFERENCES opening_chapters(study_id, chapter_id)
            );
            CREATE TABLE IF NOT EXISTS opening_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE,
                session_id TEXT NOT NULL,
                study_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                variation_key TEXT NOT NULL,
                ply INTEGER NOT NULL,
                expected_uci TEXT NOT NULL,
                played_uci TEXT NOT NULL,
                correct INTEGER NOT NULL,
                response_ms INTEGER NOT NULL,
                attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (study_id, chapter_id)
                    REFERENCES opening_chapters(study_id, chapter_id)
            );
            CREATE INDEX IF NOT EXISTS opening_attempts_progress_idx
                ON opening_attempts(
                    username COLLATE NOCASE, study_id, chapter_id,
                    variation_key, attempted_at DESC
                );
            CREATE TABLE IF NOT EXISTS opening_review_schedule (
                username TEXT NOT NULL COLLATE NOCASE,
                study_id TEXT NOT NULL,
                chapter_id TEXT NOT NULL,
                variation_key TEXT NOT NULL,
                interval_days INTEGER NOT NULL DEFAULT 1,
                due_at TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (
                    username, study_id, chapter_id, variation_key
                ),
                FOREIGN KEY (study_id, chapter_id)
                    REFERENCES opening_chapters(study_id, chapter_id)
            );
            CREATE TABLE IF NOT EXISTS opening_mastery_settings (
                username TEXT PRIMARY KEY COLLATE NOCASE,
                min_attempts INTEGER NOT NULL DEFAULT 20,
                window_attempts INTEGER NOT NULL DEFAULT 20,
                min_accuracy REAL NOT NULL DEFAULT 0.9,
                min_sessions INTEGER NOT NULL DEFAULT 3,
                delayed_recall_hours INTEGER NOT NULL DEFAULT 24
            );
        """
        for statement in training_schema.split(";"):
            if statement.strip():
                connection.execute(statement)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS lichess_connections (
                username TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,
                lichess_username TEXT NOT NULL,
                puzzle_rating INTEGER NOT NULL,
                rating_deviation REAL,
                token_fingerprint TEXT,
                rating_updates_enabled INTEGER NOT NULL DEFAULT 0,
                connected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        lichess_connection_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(lichess_connections)"
            ).fetchall()
        }
        if "token_fingerprint" not in lichess_connection_columns:
            connection.execute(
                "ALTER TABLE lichess_connections ADD COLUMN token_fingerprint TEXT"
            )
        connection.execute("""
            CREATE TABLE IF NOT EXISTS puzzle_rating_preferences (
                username TEXT NOT NULL PRIMARY KEY COLLATE NOCASE,
                target_offset INTEGER NOT NULL DEFAULT 0,
                accepted_deviation INTEGER NOT NULL DEFAULT 100,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS puzzle_history (
                username TEXT NOT NULL COLLATE NOCASE,
                puzzle_id TEXT NOT NULL REFERENCES puzzles(puzzle_id),
                source TEXT NOT NULL,
                rating INTEGER NOT NULL,
                themes TEXT NOT NULL DEFAULT '',
                fen TEXT NOT NULL,
                solution TEXT NOT NULL,
                solution_only INTEGER NOT NULL DEFAULT 0,
                game_url TEXT,
                session_id TEXT NOT NULL,
                retrieved_at TEXT NOT NULL,
                displayed_at TEXT NOT NULL,
                last_displayed_at TEXT NOT NULL,
                attempt_result INTEGER,
                attempted_at TEXT,
                marked INTEGER NOT NULL DEFAULT 0,
                marked_at TEXT,
                analysis_json TEXT,
                submission_status TEXT NOT NULL DEFAULT 'local_only',
                submission_error TEXT,
                rating_diff INTEGER,
                rating_after INTEGER,
                PRIMARY KEY (username, puzzle_id)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS puzzle_history_user_displayed_idx
            ON puzzle_history(username COLLATE NOCASE, displayed_at DESC)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS puzzle_history_user_marked_idx
            ON puzzle_history(username COLLATE NOCASE, marked, marked_at DESC)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS opening_starter_content (
                study_id TEXT NOT NULL PRIMARY KEY,
                side TEXT NOT NULL CHECK (side IN ('white', 'black')),
                explanation TEXT NOT NULL,
                plans_json TEXT NOT NULL,
                practice_positions_json TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS opening_starter_preferences (
                username TEXT NOT NULL COLLATE NOCASE,
                study_id TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (username, study_id)
            )
        """)

def save_games(games, username, *, update_existing=False):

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
                if update_existing:
                    connection.execute("""
                        UPDATE games
                        SET white_player = COALESCE(NULLIF(?, ''), white_player),
                            black_player = COALESCE(NULLIF(?, ''), black_player),
                            result = COALESCE(NULLIF(?, ''), result),
                            pgn = COALESCE(?, pgn),
                            archive_url = COALESCE(?, archive_url),
                            played_at = COALESCE(NULLIF(?, ''), played_at),
                            end_time = COALESCE(?, end_time),
                            time_control = COALESCE(NULLIF(?, ''), time_control),
                            time_class = COALESCE(NULLIF(?, ''), time_class),
                            rated = COALESCE(?, rated),
                            white_rating = COALESCE(?, white_rating),
                            black_rating = COALESCE(?, black_rating)
                        WHERE username = ? COLLATE NOCASE
                            AND chess_com_game_id = ?
                    """, (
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
                        game.get("black_rating"),
                        username,
                        game["game_id"],
                    ))
                elif game.get("end_time") is not None:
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
            selected_columns.append(column)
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
        query += " ORDER BY end_time DESC, id DESC LIMIT ? OFFSET ?"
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
            SELECT p.username, p.archive_url, p.game_id, p.has_more,
                p.games_loaded, s.last_sync_at
            FROM game_import_progress p
            LEFT JOIN game_sync_state s
                ON s.username = p.username COLLATE NOCASE
            WHERE p.username = ? COLLATE NOCASE
        """, (username.strip(),)).fetchone()

    return dict(progress) if progress else None


def get_game_sync_state(username):
    if not username or not username.strip():
        return None
    with get_connection() as connection:
        state = connection.execute("""
            SELECT last_sync_at
            FROM game_sync_state
            WHERE username = ? COLLATE NOCASE
        """, (username.strip(),)).fetchone()
    return dict(state) if state else None


def get_chess_com_sync_state(username, sync_type):
    if not username or not username.strip():
        return None
    if sync_type not in {"rapid", "games"}:
        raise ValueError("Unsupported Chess.com synchronization type")
    with get_connection() as connection:
        state = connection.execute("""
            SELECT last_successful_sync_at, last_attempt_at, next_sync_at,
                status, last_error, failure_count
            FROM chess_com_sync_state
            WHERE username = ? COLLATE NOCASE AND sync_type = ?
        """, (username.strip(), sync_type)).fetchone()
    return dict(state) if state else None


def save_chess_com_sync_state(
    username,
    sync_type,
    *,
    status,
    next_sync_at=None,
    last_error=None,
    successful=False,
    reset_failures=False,
):
    username = str(username or "").strip()
    if not username:
        raise ValueError("Chess.com username is required for sync state")
    if sync_type not in {"rapid", "games"}:
        raise ValueError("Unsupported Chess.com synchronization type")
    if status not in {"idle", "syncing", "success", "error"}:
        raise ValueError("Unsupported Chess.com synchronization status")
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO chess_com_sync_state (
                username, sync_type, last_successful_sync_at, last_attempt_at,
                next_sync_at, status, last_error, failure_count
            )
            VALUES (
                ?, ?,
                CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END,
                CURRENT_TIMESTAMP, ?, ?, ?,
                CASE WHEN ? THEN 0
                    WHEN ? = 'error' THEN 1 ELSE 0 END
            )
            ON CONFLICT(username, sync_type) DO UPDATE SET
                last_successful_sync_at = CASE
                    WHEN ? THEN CURRENT_TIMESTAMP
                    ELSE chess_com_sync_state.last_successful_sync_at
                END,
                last_attempt_at = CURRENT_TIMESTAMP,
                next_sync_at = excluded.next_sync_at,
                status = excluded.status,
                last_error = excluded.last_error,
                failure_count = CASE
                    WHEN ? THEN 0
                    WHEN excluded.status = 'error'
                        THEN chess_com_sync_state.failure_count + 1
                    ELSE chess_com_sync_state.failure_count
                END
        """, (
            username,
            sync_type,
            int(successful),
            next_sync_at,
            status,
            last_error,
            int(reset_failures or successful),
            status,
            int(successful),
            int(reset_failures or successful),
        ))


def save_chess_com_rapid_rating(username, rating):
    username = str(username or "").strip()
    if not username:
        raise ValueError("Chess.com username is required to save a rating")
    if isinstance(rating, bool) or not isinstance(rating, int) or rating <= 0:
        raise ValueError("Chess.com Rapid rating must be a positive integer")
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO chess_com_rapid_ratings (
                username, rating, last_successful_sync_at
            )
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(username) DO UPDATE SET
                rating = excluded.rating,
                last_successful_sync_at = CURRENT_TIMESTAMP
        """, (username, rating))


def get_chess_com_rapid_rating(username):
    if not username or not username.strip():
        return None
    with get_connection() as connection:
        rating = connection.execute("""
            SELECT rating, last_successful_sync_at
            FROM chess_com_rapid_ratings
            WHERE username = ? COLLATE NOCASE
        """, (username.strip(),)).fetchone()
    return dict(rating) if rating else None


def get_chess_com_api_cache(url):
    with get_connection() as connection:
        _ensure_chess_com_api_cache_table(connection)
        cached = connection.execute("""
            SELECT payload_json, etag, last_modified, cache_control,
                max_age, fetched_at
            FROM chess_com_api_cache
            WHERE url = ?
        """, (url,)).fetchone()
    if cached is None:
        return None
    result = dict(cached)
    result["payload"] = json.loads(result.pop("payload_json"))
    return result


def delete_chess_com_api_cache(url):
    with get_connection() as connection:
        _ensure_chess_com_api_cache_table(connection)
        connection.execute(
            "DELETE FROM chess_com_api_cache WHERE url = ?",
            (url,),
        )


def save_chess_com_api_cache(
    url,
    *,
    payload=None,
    etag=None,
    last_modified=None,
    cache_control=None,
    max_age=0,
):
    with get_connection() as connection:
        _ensure_chess_com_api_cache_table(connection)
        if payload is None:
            cursor = connection.execute("""
                UPDATE chess_com_api_cache
                SET etag = COALESCE(?, etag),
                    last_modified = COALESCE(?, last_modified),
                    cache_control = COALESCE(?, cache_control),
                    max_age = ?,
                    fetched_at = CURRENT_TIMESTAMP
                WHERE url = ?
            """, (
                etag,
                last_modified,
                cache_control,
                max(0, int(max_age)),
                url,
            ))
            if not cursor.rowcount:
                raise ValueError(
                    "Chess.com returned 304 without a locally cached response"
                )
            return
        connection.execute("""
            INSERT INTO chess_com_api_cache (
                url, payload_json, etag, last_modified, cache_control,
                max_age, fetched_at
            )
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(url) DO UPDATE SET
                payload_json = excluded.payload_json,
                etag = excluded.etag,
                last_modified = excluded.last_modified,
                cache_control = excluded.cache_control,
                max_age = excluded.max_age,
                fetched_at = CURRENT_TIMESTAMP
        """, (
            url,
            json.dumps(payload),
            etag,
            last_modified,
            cache_control,
            max(0, int(max_age)),
        ))


def save_game_sync_state(username):
    username = str(username or "").strip()
    if not username:
        raise ValueError("Chess.com username is required for sync state")
    with get_connection() as connection:
        connection.execute("""
            INSERT INTO game_sync_state (username, last_sync_at)
            VALUES (?, CURRENT_TIMESTAMP)
            ON CONFLICT(username) DO UPDATE SET
                last_sync_at = CURRENT_TIMESTAMP
        """, (username,))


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