# ERP-BE-CORE

FastAPI backend of ERP-SoftQare. Read the workspace `../CLAUDE.md` first.

## Commands

Run with `uv run dev.py <command>`. The last three are servers: give each its own window.

| Command | Does |
|---|---|
| `dev-up` / `dev-down` | Start or stop the Docker services. Data is kept |
| `migrate` | Bring the database up to date |
| `seed` | Fill in system data and the local test accounts. Safe to repeat |
| `check` | Lint, format check, and tests with coverage |
| `api` | API on port 8010, with reload |
| `worker` | Background jobs. Restart it after a change |
| `consumer` | Events. Restart it after a change |

```powershell
Start-Process powershell -WorkingDirectory . -ArgumentList '-NoExit','-Command','uv run dev.py api'
```

- To run the three servers in Docker instead: `docker compose -f docker-compose.dev.yml --profile app up -d --build`.
- Maintenance commands: `uv run python -m app.ops.<name>`. `create_platform_owner --email …` and `check_owner_permission` are the ones for people.
- New migration: `uv run alembic revision --autogenerate --rev-id 0004 -m "what changes"`, then review it by hand.
- The app reads `.env`. Set `ENV_FILE=.env.example` to use the example values.
- If `uv run` says `failed to canonicalize script path`, the folder was moved: `uv sync --reinstall`.
- If `uv sync` says `Access is denied`, a server is still running.

## Layout

```
app/
├── main.py            create_app(), and socket_app for uvicorn
├── consumer.py        FastStream app
├── api/v1/router.py   mounts every module's router
├── core/              framework code, no business logic, never imports modules
│   └── middlewares/
├── integrations/      email, storage, payments, sms, ai: thin adapters behind Protocols
├── modules/<module>/
│   ├── routes/<entity>_route.py
│   ├── schemas/<entity>_schema.py
│   ├── models/<entity>_model.py
│   ├── repositories/<entity>_repository.py
│   ├── services/<entity>_service.py
│   ├── dependencies/<entity>_dependency.py
│   └── constants.py  exceptions.py  events.py  handlers.py   where needed
├── jobs/              worker.py and one file per group of jobs
├── seeds/             idempotent, never overwrite an admin's edits
└── ops/               one-off commands, dry run unless --confirm
alembic/versions/      one migration per change
tests/                 factories/, unit/, integration/, test_module_boundaries.py
```

## Layers

| Layer | Names | Does |
|---|---|---|
| Route | `router = APIRouter(prefix="/users", tags=["Users"])` | HTTP only: parse, call the service, wrap the response |
| Schema | `<Entity>Create`, `Update`, `Public`, `ListQuery` | Pydantic. Inputs extend `InputModel`, which refuses unknown fields |
| Model | `User(Base)`, `Membership(TenantMixin, Base)` | Tables |
| Repository | `UserRepository(BaseRepository[User])` | Every query. Starts from `self.query()` |
| Service | `UserService` | Rules, transactions, audit, events |
| Dependency | `UserServiceDep` | Wiring |

## Rules

**Tenants**
- A tenant-owned table uses `TenantMixin`. Its migration enables and forces RLS, adds the policy and grants rights, like `_isolate` and `GRANTS` in the first one.
- Foreign keys between tenant tables include `tenant_id`.
- Never connect as `erp_owner` outside Alembic.

**Writing data**
- Change data inside `async with transaction(session):`. Nested calls join the outer one.
- Cache, sockets and jobs go through `on_commit`.
- To raise an error and still keep a change, raise after the block.
- Log every staff action with `AuditService`. Sign-in events go through `SignInLogService` (ADR-028).

**Access**
- Protect routes with `require_permissions`, `require_module` or `require_platform_permission`. Check permissions, never role names.
- For `own` and `team`, pass `tenant.scope(code)` to the service.

**Modules**
- Use another module's services, never its models, repositories or routes.
- A new module adds its permissions to `rbac/constants.py`, its code to `MODULE_REGISTRY`, and `require_module` to its routes.

**HRM (`hrm_core`)**
- The job of an employee is only in `employee_job_history`. Write rows through `JobService`, never directly.
- Personal numbers: `EncryptedString`, masked in schemas, shown only by the reveal routes, which audit it. Never log them or put them into events.
- Files of employees: private bucket, signed links, one audit entry for each link.
- Lock with `SettingsRepository.lock()` when only one change at a time is safe.
- Promotions, transfers and the like go through `LifecycleService`, never straight to the job history.

**Approvals (`approvals`)**
- Anything that needs approval registers a `SubjectType` in `app/startup.py`, calls `ApprovalService.submit`, and listens to `approvals.request.*`. `approvals` never imports the module that asks.
- Never treat a missing workflow or approver as a yes.

**Events and jobs**
- Arguments and payloads are ids, never secrets.
- Handlers use `@with_retries`, `AckPolicy.REJECT_ON_ERROR` and `consume_once`.

**General**
- Money is whole poisha. Times are UTC. Raise an `AppException` with a stable `code`.
- Two halves of the tests can run side by side: give the second `TEST_DB` and `TEST_REDIS_DB` of its own.
- Tests need the Docker services. Coverage stays at 95% or more.
- Never edit `.env`. Keep `.env.example` in step with `core/config.py`.
- Never commit.
