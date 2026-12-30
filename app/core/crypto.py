"""Field encryption for NID, TIN, passport and bank account numbers."""

import hmac
from functools import lru_cache
from hashlib import sha256
from uuid import UUID

from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.core.config import settings


@lru_cache
def _fernet() -> MultiFernet:
    return MultiFernet([Fernet(key) for key in settings.encryption_keys])


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


def blind_index(kind: str, value: str, tenant_id: UUID) -> str:
    """A fingerprint to find an encrypted value by, when the whole value is known.

    Different for every company and every kind of number. Clean the value first.
    """
    message = f"{tenant_id}:{kind}:{value}".encode()
    return hmac.new(settings.BLIND_INDEX_KEY.encode(), message, sha256).hexdigest()


class EncryptedString(TypeDecorator[str]):
    """A text column that is plain in Python and encrypted in the database.

    It cannot be searched or made unique: the same value encrypts differently each time.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else encrypt(value)

    def process_result_value(self, value, dialect):
        return None if value is None else decrypt(value)
