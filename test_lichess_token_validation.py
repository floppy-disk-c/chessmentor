import pytest

from core.lichess_api import (
    LichessInvalidTokenError,
    LichessPermissionError,
    validate_token,
)


class Response:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self.payload = payload or {}

    def json(self):
        return self.payload


def test_personal_token_validation_checks_account_and_puzzle_permission(monkeypatch):
    responses = iter([
        Response(200, {
            "username": "LichessUser",
            "perfs": {"puzzle": {"rating": 1700, "rd": 45}},
        }),
        Response(200, {"puzzle": {"id": "ignored-by-validation"}}),
    ])
    requests_seen = []

    def fake_get(url, **kwargs):
        requests_seen.append((url, kwargs))
        return next(responses)

    monkeypatch.setattr("core.lichess_api.requests.get", fake_get)

    assert validate_token("server-secret")["username"] == "LichessUser"
    assert [url.rsplit("/", 1)[-1] for url, _ in requests_seen] == [
        "account", "next"
    ]
    assert all(
        kwargs["headers"]["Authorization"] == "Bearer server-secret"
        for _, kwargs in requests_seen
    )


@pytest.mark.parametrize(
    ("status_code", "exception"),
    [(401, LichessInvalidTokenError), (403, LichessPermissionError)],
)
def test_validation_distinguishes_invalid_token_and_missing_scope(
    monkeypatch, status_code, exception
):
    monkeypatch.setattr(
        "core.lichess_api.requests.get",
        lambda *args, **kwargs: Response(status_code),
    )

    with pytest.raises(exception):
        validate_token("configured-token")
