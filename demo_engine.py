from core.engine import analyse_position

def main():
	starting_position = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

	result = analyse_position(starting_position)

	print("Best move:", result["best_move"])
	print("Evaluation:", result["evaluation"])


if __name__ == "__main__":
	main()