import argparse
from datetime import UTC, datetime, timedelta
from enum import IntEnum

import jwt
from pydantic import BaseModel, ValidationError

ALGORITHM = "HS256"

class Permission(IntEnum):
    EMPLOYEE = 1
    SUPERVISOR = 2

class UserClaims(BaseModel):
    user_id: int
    company_id: int
    permission: Permission

    @property
    def is_supervisor(self) -> bool:
        return self.permission is Permission.SUPERVISOR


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

def create_token(claims: UserClaims, secret: str, ttl: timedelta = timedelta(hours=1)) -> str:
    payload = claims.model_dump(mode="json") | {"exp": datetime.now(UTC) + ttl}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)

if __name__ == "__main__":
    from workhub_agent.settings import get_settings

    parser = argparse.ArgumentParser()
    parser.add_argument("--user", type=int, required=True)
    parser.add_argument("--company", type=int, default=1)
    parser.add_argument("--permission", type=int, choices=[1, 2], default=1)

    args = parser.parse_args()
    claims = UserClaims(user_id=args.user, company_id=args.company, permission=args.permission)

    token = create_token(claims, get_settings().jwt_secret.get_secret_value())
    print(f"Token: {token}")

    print("Decoding...")
    claims = decode_token(token, get_settings().jwt_secret.get_secret_value(), require_exp=True)
    print(claims.model_dump())
    print(claims)