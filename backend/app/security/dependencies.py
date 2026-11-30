"""Reusable FastAPI dependency; attach to business APIs only after contract approval."""

import re
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request

from .errors import InvalidAccessToken, MissingAccessToken
from .jwt import MAX_TOKEN_BYTES, AuthenticatedUser, JwtVerifier


def authentication_dependency(
    verifier: JwtVerifier,
) -> Callable[[Request], Coroutine[Any, Any, AuthenticatedUser]]:
    async def require_user(request: Request) -> AuthenticatedUser:
        values = request.headers.getlist("authorization")
        if not values:
            raise MissingAccessToken()
        if len(values) != 1 or len(values[0]) > MAX_TOKEN_BYTES + 64:
            raise InvalidAccessToken()
        match = re.fullmatch(r"(?i:Bearer) +([^\s]+)", values[0])
        if match is None:
            raise InvalidAccessToken()
        return await verifier.verify(match[1])
    return require_user
