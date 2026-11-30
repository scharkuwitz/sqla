import argparse
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from pydantic import BaseModel, ValidationError

ALGORITHM = "HS256"

ACCESS_LEVELS = {
    1: "employee - own records only",
    2: "company head - records of their own company",
    3: "master - the entire database",
}


class UserClaims(BaseModel):
    user_id: int
    company_id: int
    # User permission scope
    # 1: Employee: only has access to own records
    # 2: Head: has access to records scoped to their company
    # 3: Master: has access to everything in the base
    permission: Literal[1, 2, 3]


class InvalidToken(Exception):
    pass


def decode_token(token: str, secret: str, *, require_exp: bool) -> UserClaims:
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp"] if require_exp else []},
        )
        return UserClaims.model_validate(payload)
    except (jwt.InvalidTokenError, ValidationError) as error:
        raise InvalidToken(str(error)) from error


def create_token(claims: UserClaims, secret: str, ttl: timedelta = timedelta(days=14)) -> str:
    payload = claims.model_dump(mode="json") | {"exp": datetime.now(UTC) + ttl}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


if __name__ == "__main__":
    from workhub_agent.settings import get_settings

    parser = argparse.ArgumentParser()
    parser.add_argument("--user", type=int, required=True)
    parser.add_argument("--company", type=int, default=1)
    parser.add_argument("--permission", type=int, choices=[1, 2, 3], default=1)

    args = parser.parse_args()
    claims = UserClaims(user_id=args.user, company_id=args.company, permission=args.permission)

    token = create_token(
        claims, get_settings().jwt_secret.get_secret_value(), ttl=timedelta(hours=2)
    )
    print(f"Signed: {token}")
    print(
        f"Decoded: {decode_token(token, secret=get_settings().jwt_secret.get_secret_value(), require_exp=True)}"
    )
