COACHING_STEP = 50


def calculate_target_rating(current_rating, stage=1):

    if current_rating is None or current_rating <= 0:
        raise ValueError("Invalid current rating")

    if stage < 1:
        raise ValueError("Stage must be at least 1")

    return current_rating + (COACHING_STEP * stage)


def get_coaching_stages(current_rating):

    stages = {}

    for stage in range(1, 5):

        stages[stage] = calculate_target_rating(
            current_rating,
            stage
        )

    return stages