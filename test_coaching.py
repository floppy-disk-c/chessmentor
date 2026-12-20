from core.coaching import (
    calculate_target_rating,
    get_coaching_stages
)

from core.chess_com import get_current_rapid_rating

USERNAME = "charankarthikeya2009"

current_rating = get_current_rapid_rating(USERNAME)

print("Your current Rapid rating:", current_rating)

print("\nYour coaching stages:")

stages = get_coaching_stages(current_rating)

for stage, rating in stages.items():

    print(f"Stage {stage}: {rating}")

print("\nDefault coaching target:")

print(calculate_target_rating(current_rating))