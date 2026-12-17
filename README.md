# ERP-BE-CORE

FastAPI backend for the ERP. It currently holds only the reusable core: there are no business modules and no database yet.

## Setup

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/). Redis is optional: without it, rate limits are kept in memory.

```bash
uv sync
uv run uvicorn app.main:socket_app --port 5001 --reload
```

- Health check: http://localhost:5001/api/v1/health
- Swagger UI: http://localhost:5001/api-docs

With Docker, `docker compose up -d` starts Redis and the app on port 5000.

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

## Environment variables

Copy `.env.example` to `.env`.

| Variable | Default | Description |
|---|---|---|
| `PORT` | `5000` | Port used by `python -m app.main` |
| `JWT_SECRET` | placeholder | JWT signing secret. Set your own |
| `JWT_EXPIRES_IN` | `1d` | Token lifetime |
| `CLOUDINARY_CLOUD_NAME` | empty | Cloudinary cloud name |
| `CLOUDINARY_API_KEY` | empty | Cloudinary API key |
| `CLOUDINARY_API_SECRET` | empty | Cloudinary API secret |
| `CLIENT_URL` | `http://localhost:5173` | Allowed CORS origins, comma separated. Use `http://localhost:3000` for the local frontend |
| `REDIS_URL` | `redis://localhost:6379` | Redis URL, or `memory://` to skip Redis |
| `NODE_ENV` | `development` | Environment name |
| `LOG_LEVEL` | `info` | Log level |
