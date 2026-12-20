from database.db import get_recent_games

games = get_recent_games(5)

print("Games found:", len(games))

for game in games:

    print("-------------------------")
    print("Database ID:", game["id"])
    print("White:", game["white_player"])
    print("Black:", game["black_player"])
    print("Result:", game["result"])
    print("Date:", game["played_at"])