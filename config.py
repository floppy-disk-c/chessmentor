from pathlib import Path

APP_NAME = "ChessMentor"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATABASE_PATH = DATA_DIR / "chessmentor.db"
