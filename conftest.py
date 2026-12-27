import pytest


@pytest.fixture(autouse=True)
def disable_automatic_chess_com_sync_during_tests(monkeypatch):
    monkeypatch.setenv("CHESSMENTOR_AUTO_SYNC", "false")
