from database.db import get_recent_games
from core.analyser import analyse_game

games = get_recent_games(1)

if not games:
    print("No games found!")
else:

    game = games[0]

    print("Analysing:", game["white_player"], "vs", game["black_player"])

    results = analyse_game(game["pgn"], depth=12)

    print("\nAnalysis completed!")
    print("Total moves:", len(results))

    print("\nFirst 10 moves:")



    for move in results:

        print(move["move_number"], move["player"], move["move"])
        print("Classification:", move["classification"])

        print("Stockfish best:", move["engine_best_move"])

        print("Candidates:")

        for candidate in move["candidate_moves"]:
            print(candidate["move"], candidate["evaluation"])

        print("-" * 30)