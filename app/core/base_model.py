import importlib
import importlib.util
import pkgutil
from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid7

from sqlalchemy import DateTime, Enum, MetaData
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.timezone import utcnow


class Base(DeclarativeBase):
    """Every table has a UUIDv7 id (sortable by creation time) and UTC timestamps."""

    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012
        datetime: DateTime(timezone=True),
        dict: JSONB,
        list: JSONB,
    }

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


def enum_type(enum: type[StrEnum], name: str) -> Enum:
    """Stored as text with a check constraint, so adding a value is a simple change."""
    return Enum(
        enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [member.value for member in members],
    )


def import_all_models() -> None:
    """Register every table, so that foreign keys between modules resolve."""
    importlib.import_module("app.core.events")
    modules = importlib.import_module("app.modules")
    for module in pkgutil.iter_modules(modules.__path__):
        package = f"app.modules.{module.name}.models"
        if importlib.util.find_spec(package):
            for file in pkgutil.iter_modules(importlib.import_module(package).__path__):
                importlib.import_module(f"{package}.{file.name}")
