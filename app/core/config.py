import os
from base64 import urlsafe_b64decode
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_MARKER = "dev-only"  # noqa: S105


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Validated once at start-up. Fields without a default are required."""

    # extra="ignore": a .env may still hold variables this version no longer reads.
    model_config = SettingsConfigDict(
        env_file=os.getenv("ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENVIRONMENT: Environment = Environment.DEVELOPMENT
    LOG_LEVEL: Literal["debug", "info", "warning", "error"] = "info"
    WEB_URL: str = "http://localhost:3010"
    CORS_ORIGINS: str = "http://localhost:3010"
    MAX_BODY_BYTES: int = 10 * 1024 * 1024

    DATABASE_URL: str
    # Only Alembic needs this one, so the API can run without it.
    MIGRATION_DATABASE_URL: str | None = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 5
    REDIS_URL: str
    RABBITMQ_URL: str

    JWT_SECRET: str
    JWT_ACCESS_TTL: int = 15 * 60
    JWT_REFRESH_TTL: int = 30 * 24 * 60 * 60
    # Comma separated Fernet keys. The first encrypts, all of them decrypt.
    FIELD_ENCRYPTION_KEYS: str
    # Never changes, unlike the keys above: blind indexes cannot be made again quickly.
    BLIND_INDEX_KEY: str
    BCRYPT_ROUNDS: int = 12
    GOOGLE_SIGN_IN_ENABLED: bool = False
    GOOGLE_CLIENT_ID: str = ""

    EMAIL_PROVIDER: Literal["console", "smtp", "resend"] = "console"
    EMAIL_FROM: str = "ERP-SoftQare <no-reply@example.com>"
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 1025
    RESEND_API_KEY: str = ""
    SMS_PROVIDER: Literal["console"] = "console"
    AI_PROVIDER: Literal["mock"] = "mock"

    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""
    S3_ENDPOINT_URL: str = ""
    S3_REGION: str = "us-east-1"
    S3_BUCKET: str = ""
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""
    DOCUMENT_MAX_BYTES: int = Field(10_000_000, ge=1)
    # Files that employees are imported from
    IMPORT_MAX_BYTES: int = Field(5_000_000, ge=1)
    IMPORT_MAX_ROWS: int = Field(2000, ge=1, le=10_000)
    IMPORT_RETENTION_DAYS: int = Field(30, ge=1)

    SENTRY_DSN: str = ""

    # How long sent and handled events are kept.
    EVENT_RETENTION_DAYS: int = Field(30, ge=1)

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def encryption_keys(self) -> list[str]:
        return [k.strip() for k in self.FIELD_ENCRYPTION_KEYS.split(",") if k.strip()]

    @property
    def is_deployed(self) -> bool:
        return self.ENVIRONMENT in (Environment.STAGING, Environment.PRODUCTION)

    @model_validator(mode="after")
    def check_secrets(self) -> Self:
        if len(self.JWT_SECRET) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        keys = []
        for key in self.encryption_keys:
            try:
                keys.append(urlsafe_b64decode(key))
            except ValueError:
                raise ValueError("FIELD_ENCRYPTION_KEYS must be base64") from None
        if not keys or any(len(key) != 32 for key in keys):
            raise ValueError("FIELD_ENCRYPTION_KEYS needs 32-byte Fernet keys")
        if len(self.BLIND_INDEX_KEY) < 32:
            raise ValueError("BLIND_INDEX_KEY must be at least 32 characters")
        if max(self.DOCUMENT_MAX_BYTES, self.IMPORT_MAX_BYTES) > self.MAX_BODY_BYTES:
            raise ValueError(
                "DOCUMENT_MAX_BYTES and IMPORT_MAX_BYTES must fit in MAX_BODY_BYTES"
            )
        if self.EMAIL_PROVIDER == "resend" and not self.RESEND_API_KEY:
            raise ValueError("RESEND_API_KEY is required when EMAIL_PROVIDER=resend")
        if self.is_deployed:
            marker = DEV_SECRET_MARKER
            if (
                self.JWT_SECRET.startswith(marker)
                or self.BLIND_INDEX_KEY.startswith(marker)
                or any(key.startswith(marker.encode()) for key in keys)
            ):
                raise ValueError("Development secrets must not be used when deployed")
            if self.EMAIL_PROVIDER != "resend":
                raise ValueError("EMAIL_PROVIDER must be resend when deployed")
        return self


settings = Settings()
