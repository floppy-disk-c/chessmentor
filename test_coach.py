from core.coach import select_coaching_move

candidates = [
    {
        "move": "Nf3",
        "evaluation": 1.20
    },
    {
        "move": "Nc3",
        "evaluation": 1.10
    },
    {
        "move": "g3",
        "evaluation": 0.90
    }
]

target_rating = 850

result = select_coaching_move(
    candidates,
    target_rating
)

print("Coaching results")

for key, value in result.items():
    print(f"{key}: {value}")