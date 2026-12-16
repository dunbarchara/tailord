import jwt
from fastapi import Header, HTTPException

from app.config import settings

# The frontend signs a short-lived HS256 token per backend call. It proves the call came from
# the frontend (shared secret) and carries the signed-in user's identity, so the backend never
# trusts a bare user-id header.
TOKEN_ISSUER = "tailord-web"
TOKEN_AUDIENCE = "tailord-api"
TOKEN_ALGORITHM = "HS256"
CLOCK_SKEW_SECONDS = 10


def verify_identity_token(token: str) -> dict:
    """Return the verified claims, or raise HTTP 401."""
    if not settings.api_key:
        raise HTTPException(status_code=401, detail="Invalid token")
    try:
        return jwt.decode(
            token,
            settings.api_key,
            algorithms=[TOKEN_ALGORITHM],
            audience=TOKEN_AUDIENCE,
            issuer=TOKEN_ISSUER,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud"]},
        )
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid token") from None


def require_api_key(authorization: str | None = Header(default=None)) -> dict:
    """FastAPI dependency: verifies the `Authorization: Bearer <token>` header.

    Used on every route so only the trusted frontend can reach the backend. Returns the
    verified claims: `sub`, `email`, `name` and `picture` for a signed-in user, none of
    them for public routes. Whether the user is allowed to do anything is decided by
    get_current_user / require_approved_user.
    """
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Missing token")
    return verify_identity_token(token)
