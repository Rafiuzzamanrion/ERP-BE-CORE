import nh3


def sanitize_html(value: str) -> str:
    """Make HTML written by a person safe to store and show."""
    return nh3.clean(value)
