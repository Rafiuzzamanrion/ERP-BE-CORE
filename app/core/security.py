import asyncio
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import bcrypt
import jwt

from app.core.config import settings
from app.core.timezone import utcnow

ALGORITHM = "HS256"


@dataclass(frozen=True)
class AccessClaims:
    user_id: UUID
    tenant_id: UUID | None
    session_id: UUID
    token_version: int
    roles_version: int
    two_factor: bool
    expires_at: datetime


def _hash_password(password: str) -> str:
    salt = bcrypt.gensalt(settings.BCRYPT_ROUNDS)
    return bcrypt.hashpw(password.encode(), salt).decode()


# Compared against when the account does not exist, so that both cases take as long.
_DUMMY_HASH = _hash_password(secrets.token_urlsafe(16))


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hash_password, password)


async def verify_password(password: str, hashed: str | None) -> bool:
    raw = password.encode()
    matches = await asyncio.to_thread(
        bcrypt.checkpw, raw[:72], (hashed or _DUMMY_HASH).encode()
    )
    return matches and hashed is not None and len(raw) <= 72


def create_access_token(
    *,
    user_id: UUID,
    tenant_id: UUID | None,
    session_id: UUID,
    token_version: int,
    roles_version: int,
    two_factor: bool,
) -> str:
    now = utcnow()
    claims = {
        "typ": "access",
        "sub": str(user_id),
        "tid": str(tenant_id) if tenant_id else None,
        "sid": str(session_id),
        "tv": token_version,
        "rv": roles_version,
        "mfa": two_factor,
        "iat": now,
        "exp": now + timedelta(seconds=settings.JWT_ACCESS_TTL),
    }
    return jwt.encode(claims, settings.JWT_SECRET, algorithm=ALGORITHM)


def decode_access_token(token: str) -> AccessClaims:
    """Raises jwt.PyJWTError if the token is not one of ours or has expired."""
    claims = jwt.decode(
        token,
        settings.JWT_SECRET,
        algorithms=[ALGORITHM],
        options={"require": ["sub", "sid", "tv", "exp"]},
    )
    if claims.get("typ") != "access":
        raise jwt.InvalidTokenError("Not an access token")
    return AccessClaims(
        user_id=UUID(claims["sub"]),
        tenant_id=UUID(claims["tid"]) if claims["tid"] else None,
        session_id=UUID(claims["sid"]),
        token_version=claims["tv"],
        roles_version=claims["rv"],
        two_factor=claims["mfa"],
        expires_at=datetime.fromtimestamp(claims["exp"], tz=UTC),
    )


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """For long random tokens only. Guessable values need `hash_code`."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_code(code: str, salt: UUID) -> str:
    """Keyed, because a plain hash of six digits is reversed in no time."""
    return hmac.new(
        settings.JWT_SECRET.encode(), f"{salt}:{code}".encode(), hashlib.sha256
    ).hexdigest()


def codes_match(code: str, salt: UUID, expected: str) -> bool:
    return hmac.compare_digest(hash_code(code, salt), expected)
