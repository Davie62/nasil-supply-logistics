# Concurrency verification runbook

`select_for_update`, version checks and unique-allocation races cannot be proven on
SQLite. Four integration tests are skipped locally and must pass against PostgreSQL
before a production cutover. This runbook is the repeatable procedure for that gate.

The tests under test:

| Module | Proves |
| --- | --- |
| `core.test_workflow_concurrency` | Two simultaneous conversions return one shipment; a stale edit loses to the version check. |
| `operations.test_concurrency` | Two simultaneous issues cannot oversell stock or reuse a stale item version. |
| `accounts.test_concurrency` | Two simultaneous employee-ID allocations stay unique within a year. |

All four are `TransactionTestCase`, use real threads and connection cleanup, and are
skipped when the database does not support `SELECT ... FOR UPDATE`.

## Prerequisites

- A PostgreSQL 14+ server. The bundled `docker-compose.yml` `db` service is enough.
- `.venv` with `requirements.txt` installed (includes `psycopg[binary]`).
- A login allowed to create and drop a test database. The Compose user is a
  superuser; an external user needs `CREATEDB`.
- No production credentials in this shell. The tests create and drop a separate
  `test_*` database and never touch an existing application database.

## 1. Start PostgreSQL

```bash
docker compose up -d db
docker compose ps db          # wait for STATUS "healthy"
```

If Docker is unavailable, use any reachable PostgreSQL instance instead and export the
same variables in step 2.

## 2. Point Django at PostgreSQL

Bash:

```bash
export DJANGO_DEBUG=true
export DJANGO_DB_ENGINE=postgresql
export POSTGRES_DB=nasil
export POSTGRES_USER=nasil
export POSTGRES_PASSWORD=nasil-local-only
export POSTGRES_HOST=127.0.0.1
export POSTGRES_PORT=5432
export POSTGRES_SSLMODE=disable   # local Compose only; keep verify-full remotely
```

PowerShell:

```powershell
$env:DJANGO_DEBUG = 'true'
$env:DJANGO_DB_ENGINE = 'postgresql'
$env:POSTGRES_DB = 'nasil'
$env:POSTGRES_USER = 'nasil'
$env:POSTGRES_PASSWORD = 'nasil-local-only'
$env:POSTGRES_HOST = '127.0.0.1'
$env:POSTGRES_PORT = '5432'
$env:POSTGRES_SSLMODE = 'disable'
```

`DJANGO_DEBUG=true` is required because settings refuse SQLite in production and this
is a throwaway test database. Use a dedicated least-privileged role for a real host.

## 3. Run the gate

```bash
.venv/Scripts/python.exe manage.py test \
  accounts.test_concurrency \
  operations.test_concurrency \
  core.test_workflow_concurrency \
  --parallel 1 -v 2
```

On Linux the interpreter path is `.venv/bin/python`.

Expected result:

```text
Ran 4 tests in <time>
OK
```

There must be **no skipped tests**. A skip means Django never reached PostgreSQL:

```text
skipped "Database doesn't support feature(s): has_select_for_update"
```

Fix the environment variables (normally `DJANGO_DB_ENGINE` still defaults to SQLite
when `DJANGO_DEBUG=true`) and rerun.

## 4. Run the full suite on the same database

Concurrency passing alone does not clear the release. Run the canonical suite once
against PostgreSQL so migrations, JSON fields and constraint behaviour are also
exercised there:

```bash
.venv/Scripts/python.exe manage.py test --parallel 1
```

## 5. Tear down

```bash
docker compose down          # keeps the local development volume
docker compose down -v       # also deletes local development data
```

The test database is dropped by Django at the end of the run.

## Failure handling

- **Stale write won instead of failing**: inspect the version check and lock scope in
  the workflow service before changing the test. Do not relax the assertion.
- **Duplicate shipment or employee ID**: capture the failing IDs and the service
  transaction boundary. This blocks release until fixed.
- **Oversold stock**: capture item quantity, movements and versions. This blocks
  release until fixed.
- **Connection or teardown hang**: the tests close thread-local connections; check
  for a leaked `atomic()` block or a manually opened connection in the code under
  test rather than deleting the cleanup.

Record the command, PostgreSQL version, commit hash and result in the release
evidence. PostgreSQL-only checks skipped on SQLite are not release evidence.
