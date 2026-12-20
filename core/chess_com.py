import requests
import chess.pgn
import io

BASE_URL = "https://api.chess.com/pub/player"


def get_archives(username):
    url = f"{BASE_URL}/{username}/games/archives"

    headers = {
        "User-Agent": "ChessMentor/1.0"
    }

    response = requests.get(url, headers=headers, timeout=20)
    response.raise_for_status()

    return response.json().get("archives", [])


def fetch_monthly_games(archive_url):
    headers = {
        "User-Agent": "ChessMentor/1.0"
    }

    response = requests.get(
        archive_url,
        headers=headers,
        timeout=30
    )

    response.raise_for_status()

    return response.json().get("games", [])


def parse_game(game):
    pgn_text = game.get("pgn", "")

    if not pgn_text:
        return None

    pgn = chess.pgn.read_game(io.StringIO(pgn_text))

    if pgn is None:
        return None

    headers = pgn.headers

    return {
        "game_id": game.get("url"),
        "white": headers.get("White", "Unknown"),
        "black": headers.get("Black", "Unknown"),
        "result": headers.get("Result", "*"),
        "pgn": pgn_text,
        "date": headers.get("Date", ""),
        "time_control": headers.get("TimeControl", ""),
        "time_class": game.get("time_class", ""),
        "rated": game.get("rated", False),
        "white_rating": game.get("white", {}).get("rating"),
        "black_rating": game.get("black", {}).get("rating")
    }


def fetch_all_games(username):
    archives = get_archives(username)

    all_games = []

    for archive in archives:
        games = fetch_monthly_games(archive)

        for game in games:
            parsed = parse_game(game)

            if parsed:
                all_games.append(parsed)

    return all_games

def get_current_rapid_rating(username):

    url = f"{BASE_URL}/{username}/stats"

    headers = {
        "User-Agent": "ChessMentor/1.0"
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=20
    )

    response.raise_for_status()

    stats = response.json()

    rapid_data = stats.get("chess_rapid", {})

    last_game = rapid_data.get("last", {})

    rating = last_game.get("rating")

    if rating is None:
        raise ValueError("Could not find your Rapid rating.")

    return rating