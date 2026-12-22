import re
import unicodedata


def slugify(value: str) -> str:
    """Same rules as the frontend's lib/slug.ts (lower, strict).

    Returns "" when nothing in the value is Latin, e.g. a Bangla name.
    """
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9\s-]", "", ascii_text.lower())
    return re.sub(r"[\s-]+", "-", words).strip("-")
