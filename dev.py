"""Commands for local development: `uv run dev.py <command>`."""

import subprocess
import sys

COMPOSE = ["docker", "compose", "-f", "docker-compose.dev.yml"]
COMMANDS: dict[str, list[list[str]]] = {
    "dev-up": [[*COMPOSE, "up", "-d", "--wait"]],
    # Keeps the data. Add `-v` to the docker command yourself to delete it.
    "dev-down": [[*COMPOSE, "down"]],
    "migrate": [["alembic", "upgrade", "head"]],
    "seed": [[sys.executable, "-m", "app.seeds.run", "--dev"]],
    "api": [
        [
            "uvicorn",
            "app.main:socket_app",
            "--port",
            "8000",
            "--no-access-log",
            "--reload",
            "--reload-dir",
            "app",
        ]
    ],
    "worker": [["arq", "app.jobs.worker.WorkerSettings"]],
    "consumer": [["faststream", "run", "app.consumer:app"]],
    "check": [
        ["ruff", "check", "."],
        ["ruff", "format", "--check", "."],
        ["pytest", "-q", "--cov"],
    ],
}


def main() -> int:
    name = sys.argv[1] if len(sys.argv) == 2 else ""
    if name not in COMMANDS:
        print(f"Usage: uv run dev.py <{' | '.join(COMMANDS)}>")
        return 2
    for command in COMMANDS[name]:
        if code := subprocess.run(command, check=False).returncode:  # noqa: S603
            return code
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
