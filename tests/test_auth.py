from datetime import timedelta

import jwt
import pytest

from workhub_agent.auth import ALGORITHM, InvalidToken, UserClaims, create_token, decode_token

SECRET = "test-secret-" + "x" * 64
CLAIMS = UserClaims(user_id=15, company_id=20, permission=2)


def test_round_trip() -> None:
    token = create_token(CLAIMS, SECRET)
    assert decode_token(token, SECRET, require_exp=True) == CLAIMS


def test_expired_token_is_rejected() -> None:
    token = create_token(CLAIMS, SECRET, ttl=timedelta(seconds=-1))
    with pytest.raises(InvalidToken):
        decode_token(token, SECRET, require_exp=False)


def test_wrong_secret_is_rejected() -> None:
    token = create_token(CLAIMS, SECRET)
    with pytest.raises(InvalidToken):
        decode_token(token, "another-secret-" + "y" * 64, require_exp=True)


def test_missing_exp_depends_on_require_exp() -> None:
    token = jwt.encode(CLAIMS.model_dump(), SECRET, algorithm=ALGORITHM)
    assert decode_token(token, SECRET, require_exp=False) == CLAIMS
    with pytest.raises(InvalidToken):
        decode_token(token, SECRET, require_exp=True)


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"user_id": 1, "company_id": 1, "permission": 4}, id="unknown-permission"),
        pytest.param({"user_id": 1, "permission": 1}, id="missing-company"),
        pytest.param({"user_id": "abc", "company_id": 1, "permission": 1}, id="non-numeric-user"),
    ],
)
def test_invalid_claims_are_rejected(payload: dict[str, object]) -> None:
    token = jwt.encode(payload, SECRET, algorithm=ALGORITHM)
    with pytest.raises(InvalidToken):
        decode_token(token, SECRET, require_exp=False)


def test_other_algorithms_are_rejected() -> None:
    token = jwt.encode(CLAIMS.model_dump(), SECRET, algorithm="HS512")
    with pytest.raises(InvalidToken):
        decode_token(token, SECRET, require_exp=False)


def test_malformed_token_is_rejected() -> None:
    with pytest.raises(InvalidToken):
        decode_token("not-a-jwt", SECRET, require_exp=False)
