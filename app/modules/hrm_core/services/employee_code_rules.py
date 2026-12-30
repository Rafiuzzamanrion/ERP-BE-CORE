"""Employee codes such as EMP-0001, made from a pattern that each company chooses."""

import re
from datetime import date

_SEQ = re.compile(r"\{seq(?::0([2-8]))?\}")
_PATTERN = re.compile(r"(?:[A-Za-z0-9/_.-]|\{year\}|\{seq(?::0[2-8])?\})+")
MAX_PATTERN = 32


def check_pattern(pattern: str) -> str:
    if (
        len(pattern) > MAX_PATTERN
        or not _PATTERN.fullmatch(pattern)
        or len(_SEQ.findall(pattern)) != 1
    ):
        raise ValueError(
            "The pattern needs {seq} or {seq:04} once, and may have {year}, letters, "
            "digits and - / _ ."
        )
    return pattern


def render(pattern: str, number: int, joined: date) -> str:
    code = _SEQ.sub(lambda found: str(number).zfill(int(found[1] or 1)), pattern)
    return code.replace("{year}", str(joined.year))
