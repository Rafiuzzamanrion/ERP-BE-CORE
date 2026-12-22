from typing import Literal

from pydantic import BaseModel

Status = Literal["ok", "error"]


class HealthPublic(BaseModel):
    status: Status
    checks: dict[str, Status] = {}
