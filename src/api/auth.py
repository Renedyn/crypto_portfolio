from datetime import UTC, datetime, timedelta
from secrets import compare_digest
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .schemas import Credentials, Token

bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")
TOKEN_TTL = timedelta(minutes=30)
ALGORITHM = "HS256"


def unauthorized() -> HTTPException:
    return HTTPException(
        401,
        "Требуется действительная авторизация",
        headers={"WWW-Authenticate": "Bearer"},
    )


def issue_token(credentials: Credentials, settings: Settings) -> Token:
    name_ok = compare_digest(credentials.username.encode(), settings.username.encode())
    password_ok = compare_digest(
        credentials.password.get_secret_value().encode(), settings.password.encode()
    )
    if not (name_ok and password_ok):
        raise unauthorized()
    now = datetime.now(UTC)
    claims = {"sub": settings.username, "iat": now, "exp": now + TOKEN_TTL}
    signed = jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)
    return Token(access_token=signed, expires_in=int(TOKEN_TTL.total_seconds()))


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if credentials is None:
        raise unauthorized()
    settings: Settings = request.app.state.settings
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise unauthorized() from None
    if payload["sub"] != settings.username:
        raise unauthorized()
    return payload["sub"]


User = Annotated[str, Depends(current_user)]
