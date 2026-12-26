import json
from pathlib import Path

import chess
import chess.engine
import pytest

from core.tactical_detection.tactical_outcome import (
    _analyse_branch,
    evaluate_tactical_outcome,
)


DATASET = (
    Path(__file__).parents[1]
    / "data"
    / "benchmark"
    / "lichess_pin_1000.jsonl"
)


class ScriptedEngine:
    def __init__(self, defense_line):
        self.defense_line = defense_line

    def analyse(self, board, limit, *, multipv=None, root_moves=None):
        score = chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)
        if root_moves is None:
            return [{"pv": [self.defense_line[0]], "score": score}]
        return {"pv": self.defense_line, "score": score}


def _puzzle_by_id(puzzle_id):
    with DATASET.open(encoding="utf-8") as puzzle_file:
        return next(
            puzzle
            for puzzle in map(json.loads, puzzle_file)
            if puzzle["PuzzleId"] == puzzle_id
        )


@pytest.mark.parametrize("puzzle_id", ["HCLhd", "U5O56"])
def test_dataset_puzzle_defensive_line_ending_in_mate_is_profitable(puzzle_id):
    puzzle = _puzzle_by_id(puzzle_id)
    board = chess.Board(puzzle["FEN"])
    moves = [chess.Move.from_uci(uci) for uci in puzzle["MovesUCI"]]

    board.push(moves[0])
    candidate = moves[1]
    branch_line = moves[2:]
    board_after_candidate = board.copy()
    board_after_candidate.push(candidate)

    result = evaluate_tactical_outcome(
        board,
        candidate,
        attacker_squares=[candidate.to_square],
        target_squares=[board_after_candidate.king(not board.turn)],
        engine=ScriptedEngine(branch_line),
        multipv=1,
        candidate_depth=1,
        branch_depth=1,
        max_plies=len(branch_line),
    )

    assert result.status == "PROFITABLE"
    assert result.is_profitable is True
    assert result.is_acceptable is True
    assert result.branches[0].terminal_result == "CHECKMATE_WIN"
    assert result.branches[0].pv_uci == [move.uci() for move in branch_line]


def test_stalemate_terminal_position_is_recorded_as_a_draw():
    board = chess.Board("8/4k3/8/8/8/3n4/K7/2q5 b - - 0 1")
    move = chess.Move.from_uci("d3c5")

    branch = _analyse_branch(
        board,
        board,
        [],
        move,
        {
            "pv": [move],
            "score": chess.engine.PovScore(
                chess.engine.Cp(0), chess.WHITE
            ),
        },
        chess.WHITE,
        max_plies=1,
        resolution_grace=0,
    )

    assert branch.terminal_result == "DRAW"
    assert branch.resolved is True
    assert "stalemate" in branch.resolution_reason
