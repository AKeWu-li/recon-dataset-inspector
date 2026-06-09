# Recoverable Workflow V0 - Stage 1

## Architecture Boundary

Stage 1 prepares the API and persistence layer for a recoverable long-running
workflow. The long-running work remains owned by Celery plus SQL database state
plus stable file artifacts.

LangGraph remains responsible for synchronous Agent diagnosis and report
question-answering. Stage 1 does not introduce a LangGraph Checkpointer because
the long-running image and COLMAP work is not executed inside LangGraph nodes.

## Completed In Stage 1

- Importing `backend.main` no longer creates database tables.
- Tests use temporary SQLite files and explicitly initialize test schema.
- SQLite connections enable `PRAGMA foreign_keys=ON` through a SQLAlchemy
  connection event.
- `Job` now has ownership, idempotency, fingerprint, and recovery status fields.
- `JobBatch` exists for future batch-level progress.
- `POST /api/v1/jobs/` supports request-level idempotency.
- Job and Agent HTTP routes are owner-scoped.
- `GET /api/v1/jobs/{id}` returns recovery status fields.
- MCP tools are disabled by default and require trusted internal mode.
- A compatible Alembic migration supports empty temporary databases and legacy
  databases already stamped at `8b5e919047df`.

## First Local Development Startup

Run migrations explicitly before starting the API:

```powershell
alembic upgrade head
uvicorn backend.main:app --reload
```

Application import no longer calls `Base.metadata.create_all(bind=engine)`.
Production and default imports must not depend on import-time schema creation.

## Migration Compatibility Strategy

Historical migrations are left unchanged:

- `7bc3221cf11f_init_database_schema.py`
- `8b5e919047df_add_users_table.py`

The Stage 1 migration inspects the current schema before creating tables,
adding columns, indexes, or constraints. This supports two cases:

- Empty database: `alembic upgrade head` creates `users`, `jobs`,
  `agent_conversations`, `job_batches`, and `alembic_version`.
- Existing legacy database: existing rows in `users`, `jobs`, and
  `agent_conversations` are preserved while recovery columns and `job_batches`
  are added.

SQLite cannot safely add every foreign key or unique constraint with a plain
`ALTER TABLE`, so the migration uses Alembic batch operations for the existing
`jobs` table.

If `job_batches` already exists, the migration checks required columns,
`FOREIGN KEY(job_id) REFERENCES jobs(id)`, and
`UNIQUE(job_id, step_name, batch_key)`. If the table is incomplete or
incompatible, the migration fails fast with a clear error instead of silently
skipping or attempting an unsafe repair.

Existing `users`, `jobs`, and `agent_conversations` tables must contain their
core business columns. Missing core columns fail fast. Ordinary missing indexes
with known safe definitions may be added.

Production migration strategy is forward-only after backup. Do not rely on
downgrade to recover production data; restore the pre-upgrade database backup if
the upgrade must be rolled back.

Development downgrade only removes Stage 1 additions: `job_batches`, recovery
fields, indexes, and constraints. It preserves historical `jobs` and
`agent_conversations` tables but does not promise an exact reconstruction of the
theoretical `8b5e919047df` schema.

## Test Database Isolation

Pytest fixtures point `DATABASE_URL` at a temporary SQLite file for the test
session. The schema is created and dropped explicitly through `Base.metadata`
for each test.

The test suite sets `DATABASE_URL` to a temporary SQLite file before importing
`backend.database`, `backend.main`, routers, services, or tools. This ensures
global `engine` and `SessionLocal()` usages also point at the temporary test
database rather than `recon_jobs.db`.

Alembic migration tests set `ALEMBIC_DATABASE_URL` to a temporary SQLite file.
They do not run migrations against `recon_jobs.db`.

## Job Ownership

New jobs are bound to `current_user.id` through `jobs.user_id`.

Normal job APIs only query jobs owned by the current user. Legacy jobs with
`user_id IS NULL` are intentionally hidden from normal user APIs until an
operator runs an explicit backfill.

No administrator role is added in Stage 1.

## MCP Security Boundary

V0 treats MCP as a trusted internal administrator tool, not as an ordinary
multi-user public API.

Default:

```powershell
$env:ENABLE_TRUSTED_INTERNAL_MCP = "false"
```

When this flag is not explicitly set to `true`, MCP server startup and MCP tool
execution reject access.

Trusted internal mode:

```powershell
$env:ENABLE_TRUSTED_INTERNAL_MCP = "true"
python -m backend.mcp_server
```

Only use this mode in trusted local or protected-network environments. V0 MCP
does not implement transport authentication, OAuth/JWT, or caller identity
mapping. Do not expose it publicly. If MCP is later opened to external Agents,
add transport-layer authentication and map the caller identity to application
users before allowing job reads.

Legacy `user_id IS NULL` jobs are rejected by MCP by default so MCP does not
bypass normal HTTP API ownership policy.

## Idempotency-Key vs Input Fingerprint

`Idempotency-Key` is a client-provided request header. It prevents duplicate
submissions by the same user.

`input_fingerprint` is calculated by the server from canonical JSON containing:

- `pipeline_version`
- normalized input path
- normalized output path
- `blur_threshold`
- `batch_size`
- a non-recursive image manifest sorted by case-folded relative path

The image manifest stores relative path, size, and `mtime_ns`. It does not hash
the full image contents in Stage 1.

Rules:

- Same user, same key, same fingerprint: return the existing job.
- Same user, same key, different fingerprint: return HTTP 409.
- Different users may reuse the same key.
- A normalized output path may only be used by one job.

## Concurrent Duplicate Submission

Stage 1 uses database uniqueness as the final guard. The API catches
`IntegrityError`, rolls back, then reloads the already-created job for the same
`(user_id, idempotency_key)`.

Only the request that successfully inserts the job dispatches Celery or
BackgroundTasks. A competing duplicate request returns the existing job and does
not dispatch work.

## Not Implemented Until Stage 2

- Image quality batch processing and recovery.
- Batch `.done.json` artifact markers.
- Atomic CSV, JSON, Markdown, PNG, and bat writes.
- Celery retry configuration and late ack behavior.
- after-COLMAP artifact idempotency.
- COLMAP internal checkpoint or resume.
- LangGraph Checkpointer or Agent conversation resume.

## Real Database Manual Commands

These commands are for human review and have not been executed by this stage.

Create a backup before running migrations:

```powershell
Copy-Item `
  -LiteralPath "C:\Users\AKeWu\Desktop\Code_Study\recon-dataset-inspector\recon_jobs.db" `
  -Destination "C:\Users\AKeWu\Desktop\Code_Study\recon-dataset-inspector\recon_jobs.backup.before_recovery_stage1.db"
```

Run the compatible migration after reviewing the backup:

```powershell
alembic upgrade head
```

Verify row counts after upgrade:

```powershell
sqlite3 .\recon_jobs.db `
  "SELECT 'users', COUNT(*) FROM users UNION ALL SELECT 'jobs', COUNT(*) FROM jobs UNION ALL SELECT 'agent_conversations', COUNT(*) FROM agent_conversations;"
```

If a legacy database has no `alembic_version` table but already has the old
schema, stamp it only after backup and manual inspection:

```powershell
alembic stamp 8b5e919047df
alembic upgrade head
```

For the current local database, there is exactly one user and existing legacy
jobs have `user_id IS NULL`. After backup and migration, an operator may bind
legacy jobs to that user with:

```powershell
sqlite3 .\recon_jobs.db `
  "UPDATE jobs SET user_id = (SELECT id FROM users LIMIT 1) WHERE user_id IS NULL;"
```

This backfill command has not been executed.
