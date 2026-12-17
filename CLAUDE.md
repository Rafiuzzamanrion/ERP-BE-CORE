# ERP-BE-CORE

FastAPI backend. Read the workspace `../CLAUDE.md` first.

## Commands

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

## Run locally

Start the server in its own terminal window, so it keeps running after the agent stops:

```powershell
Start-Process powershell -WorkingDirectory . -ArgumentList '-NoExit','-Command','uv run uvicorn app.main:socket_app --host 127.0.0.1 --port 5001 --reload'
```

- Health check: http://localhost:5001/api/v1/health
- Redis is optional: `docker compose up -d redis`
- If `uv run` reports `uv trampoline failed to canonicalize script path`, the folder was moved. Run `uv sync --reinstall`.

## Rules

- Reuse `app/core`, `app/infrastructure` and `app/schemas` before building anything new. Anything used twice becomes shared.
- Return every response through `ApiResponse`. Raise `AppException` for expected errors.
- Tests must pass without Redis or any other running service.
- Never edit `.env`. Document new variables in `.env.example`.
- Never commit.
