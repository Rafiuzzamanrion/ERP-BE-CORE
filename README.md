# ERP-BE-CORE

Backend of ERP-SoftQare, a multi-tenant SaaS ERP. It holds the platform foundation: tenants, identity, roles, module access, audit, notifications, events and jobs.

## Setup

You need [uv](https://docs.astral.sh/uv/) and Docker Desktop.

```bash
uv sync
cp .env.example .env
uv run dev.py dev-up
uv run dev.py migrate
uv run dev.py seed
```

Then start each of these in its own window:

```bash
uv run dev.py api
uv run dev.py worker
uv run dev.py consumer
```

- API docs: http://localhost:8010/api-docs
- Emails sent locally: http://localhost:8035
- Local test accounts: `app/seeds/dev_accounts.py`

## Checks

```bash
uv run dev.py check
```

The tests use the Docker services and their own database.

See [CLAUDE.md](CLAUDE.md) for the layout and rules, and [.env.example](.env.example) for every setting.
