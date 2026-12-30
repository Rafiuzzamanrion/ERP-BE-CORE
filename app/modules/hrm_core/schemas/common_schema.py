from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    Field,
    StringConstraints,
)

from app.core.pagination import ListQuery
from app.core.types import InputModel, PublicModel
from app.modules.hrm_core.services import personal_number_rules


def _empty_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


def optional_text(length: int):
    """Text that may be left empty. Empty is stored as nothing."""
    text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=length)]
    return Annotated[text | None, BeforeValidator(_empty_to_none)]


def _personal_number(kind: str):
    clean = Annotated[
        str,
        Field(max_length=40),
        AfterValidator(lambda value: personal_number_rules.clean(kind, value)),
    ]
    return Annotated[clean | None, BeforeValidator(_empty_to_none)]


Nid = _personal_number("nid")
Tin = _personal_number("tin")
Bin = _personal_number("bin")
PassportNumber = _personal_number("passport_number")

Code = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=20, pattern=r"^[\w./-]+$"
    ),
]


class Address(InputModel):
    line: optional_text(200) = None
    area: optional_text(100) = None
    upazila: optional_text(100) = None
    district: optional_text(60) = None
    postcode: optional_text(10) = None

    @classmethod
    def stored(cls, value: Self | dict | None) -> dict | None:
        """Nothing at all, rather than five empty lines."""
        data = value.model_dump() if isinstance(value, cls) else value
        return data if data and any(data.values()) else None


class Ref(PublicModel):
    id: UUID
    name: str


class PersonRef(Ref):
    employee_code: str
    photo_url: str | None


class Revealed(BaseModel):
    value: str | None


type State = Literal["active", "archived", "all"]


class StateQuery(ListQuery):
    state: State = "active"
