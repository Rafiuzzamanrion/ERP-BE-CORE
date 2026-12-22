"""Modules may use each other's services, never each other's tables or queries."""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).parent.parent / "app"
MODULES = APP / "modules"
PRIVATE = {"models", "repositories", "routes"}
FILES = sorted(MODULES.rglob("*.py"))


def imports(path: Path):
    """Yield the module path of every import."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(MODULES).as_posix())
def test_module_boundaries(path: Path):
    own = path.relative_to(MODULES).parts[0]
    for module in imports(path):
        parts = module.split(".")
        if parts[:2] != ["app", "modules"] or len(parts) < 4 or parts[2] == own:
            continue
        assert parts[3] not in PRIVATE, f"{path.name} imports {module}"


@pytest.mark.parametrize("folder", ["core", "integrations"])
def test_framework_code_does_not_know_the_modules(folder: str):
    for path in (APP / folder).rglob("*.py"):
        for module in imports(path):
            assert not module.startswith("app.modules"), f"{path} imports {module}"


def test_routes_do_not_touch_the_database():
    for path in MODULES.glob("*/routes/*.py"):
        for module in imports(path):
            assert "sqlalchemy" not in module, path
            assert ".repositories" not in module, path
            assert ".models" not in module, path
