# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Backend — run from project root using the venv
.venv/bin/pytest                       # all tests
.venv/bin/pytest tests/test_foo.py     # single file
.venv/bin/pytest tests/test_foo.py::TestClass::test_method  # single test
.venv/bin/pytest -x                    # stop on first failure
.venv/bin/python -m uvicorn simulata.api.server:app --reload --port 8000  # API server

# Frontend — MUST use wsl bash (Windows npm can't handle WSL UNC paths)
wsl bash -c 'source ~/.nvm/nvm.sh && cd /home/aaron/repos/Simulata/ui && npm run dev'    # dev server (port 5173)
wsl bash -c 'source ~/.nvm/nvm.sh && cd /home/aaron/repos/Simulata/ui && npm run build'  # typecheck + build

# Infrastructure
docker compose up -d                   # PostgreSQL + MinIO
```

## Architecture

**DDS deployment testing framework.** Users upload RTI Connext DDS XML profiles, create test scenarios (or auto-generate from templates), execute them, and view results via a web UI with live WebSocket event streaming and DAG topology visualization.

### Data flow

```
DDS XML → parser → DdsProfile (Pydantic) → stored in DB as JSONB, XML in S3/MinIO
                                          ↓
TestScenario (phases/actions/assertions) → ScenarioExecutor
                                          ↓
            SimulatedParticipant ←→ SimulatedTransport (in-process pub/sub)
                                          ↓
                              EventTracker (bounded deque + callbacks)
                                          ↓
                        WsBroadcaster → WebSocket clients (UI)
                                          ↓
                              RunReport → DB (JSONB summary)
```

### Key module roles

- **`simulata/engine/`** — Core simulation: `SimulationRunner` orchestrates participants via `SimulatedTransport`. Transport matches writers↔readers by topic+domain, enforces QoS compatibility.
- **`simulata/dds_profile/`** — Parses RTI DDS XML into `DdsProfile` model. `validator.py` checks QoS compatibility. `mapper.py` converts profiles to engine `SimulationConfig`.
- **`simulata/scenario/`** — `ScenarioExecutor` runs phased test plans (setup→test→teardown) with typed actions (`start_participant`, `send_messages`, `wait`) and assertions (`all_messages_received`, `max_latency`, `no_errors`). `templates.py` auto-generates scenarios from profile topology.
- **`simulata/events/`** — `EventTracker` uses a bounded `deque(maxlen=50_000)` with thread-safe recording and callback hooks. `_total_recorded` counter tracks true count even after eviction.
- **`simulata/api/server.py`** — FastAPI app. `WsBroadcaster` uses per-client asyncio Queues (not per-event tasks) to prevent task explosion under load. `_build_config_snapshot()` extracts topology for the DAG graph.
- **`simulata/db/`** — Async SQLAlchemy + asyncpg on PostgreSQL. All JSON-heavy columns use JSONB. No SQLite fallback.
- **`simulata/storage.py`** — `StorageBackend` ABC with `S3Storage` (boto3/MinIO) and `InMemoryStorage` (tests). DDS XML files stored in S3, not in the DB.

### Controller/Runner separation

Designed for distributed k8s execution. Controller (FastAPI) orchestrates; Runners are standalone containers that report events back via `HttpReporter`. In-process mode uses `InProcessReporter`. Env vars: `SIMULATA_CONTROLLER_URL`, `SIMULATA_RUN_ID`, `SIMULATA_PARTICIPANT_CONFIG`.

## Conventions

- Python 3.10+ with `from __future__ import annotations`. Use `X | None` union syntax.
- `str` enums for serializable constants (e.g., `class RunStatus(str, Enum)`).
- Pydantic models at API/config boundaries; dataclasses for internal data holders.
- pytest with `asyncio_mode = "auto"` — async test functions just work, no `@pytest.mark.asyncio` needed.
- Frontend: React 18 + TypeScript + Vite + Tailwind with custom `navy`/`midnight` dark theme colors. All node commands via `wsl bash -c`.

## Environment

- `DATABASE_URL` — PostgreSQL connection (default: `postgresql+asyncpg://simulata:simulata@localhost:5432/simulata`)
- `S3_ENDPOINT`, `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` — MinIO/S3 for XML storage
- Test fixtures in `tests/fixtures/` (DDS XML files like `multi_domain.xml`)
- `set_storage(InMemoryStorage())` to override S3 in tests
