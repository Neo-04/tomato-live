import time

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer

from app.config import settings


def key():
    if len(settings.jwt_secret) < 32:
        raise HTTPException(503, "Set JWT_SECRET to at least 32 random characters")
    return settings.jwt_secret


def token(actor):
    return jwt.encode(
        dict(sub=actor["id"], role=actor["role"], exp=int(time.time()) + 86400),
        key(),
        algorithm="HS256",
    )


def current(auth=Depends(HTTPBearer(auto_error=False))):
    if auth:
        try:
            return jwt.decode(
                auth.credentials,
                key(),
                algorithms=["HS256"],
                options={"require": ["exp", "sub", "role"]},
            )
        except jwt.InvalidTokenError:
            pass
    raise HTTPException(401, "Missing or invalid token")


def require(user, role, owner=None):
    if user["role"] != role or (owner is not None and str(owner) != user["sub"]):
        raise HTTPException(403, "Access denied")
