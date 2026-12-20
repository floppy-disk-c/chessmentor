## Rating-Aware Coaching System

This is a core requirement of ChessMentor.

1. Coaching target = Current Chess.com Rapid rating + 200.
2. The target updates automatically when the user's rating changes.
3. Stockfish's strongest move is used as a reference, not automatically
   as the recommended coaching move.
4. ChessMentor generates multiple candidate moves.
5. It selects an understandable, strategically sound move appropriate
   for the coaching target.
6. Explanations must teach chess principles, plans, threats and reasoning.
7. The engine's best move and evaluation must always be preserved
   separately from the coaching recommendation.
8. The objective is to develop independent chess thinking, not memorisation.