"""FastAPI server for Simulata web UI — async with PostgreSQL."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from simulata.config import SimulationConfig
from simulata.db.database import async_session, engine
from simulata.db.models import Base, DdsProfileRecord, Run, RunEvent, Simulation, TestScenarioRecord
from simulata.db.store import Store
from simulata.dds_profile.models import DdsProfile
from simulata.dds_profile.parser import parse_xml
from simulata.dds_profile.validator import validate_profile
from simulata.engine.reporter import InProcessReporter
from simulata.engine.runner import RunResult, SimulationRunner
from simulata.events.types import SimulationEvent
from simulata.scenario.executor import ScenarioExecutor
from simulata.scenario.models import TestScenario
from simulata.scenario.builder import build_from_legacy
from simulata.scenario.templates import generate_scenario, list_templates
from simulata.storage import get_storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


app = FastAPI(title="Simulata", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory state for active runs
_active_runs: dict[str, dict] = {}  # run_uuid -> state


class WsBroadcaster:
    """Queue-based WebSocket broadcaster — prevents asyncio task explosion."""

    def __init__(self) -> None:
        self._clients: dict[WebSocket, asyncio.Queue] = {}
        self._tasks: dict[WebSocket, asyncio.Task] = {}

    def add_client(self, ws: WebSocket) -> None:
        q: asyncio.Queue = asyncio.Queue(maxsize=5000)
        self._clients[ws] = q
        self._tasks[ws] = asyncio.create_task(self._sender(ws, q))

    def remove_client(self, ws: WebSocket) -> None:
        task = self._tasks.pop(ws, None)
        if task:
            task.cancel()
        self._clients.pop(ws, None)

    def broadcast(self, message: str) -> None:
        stale: list[WebSocket] = []
        for ws, q in self._clients.items():
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                stale.append(ws)
        for ws in stale:
            self.remove_client(ws)

    async def _sender(self, ws: WebSocket, q: asyncio.Queue) -> None:
        try:
            while True:
                msg = await q.get()
                batch = [msg]
                while not q.empty() and len(batch) < 50:
                    batch.append(q.get_nowait())
                for m in batch:
                    await ws.send_text(m)
        except Exception:
            pass


def _build_config_snapshot(profile: DdsProfile) -> dict:
    """Convert DdsProfile topology into the format SimulationGraph expects."""
    topics = [{"name": t.name} for t in profile.all_topics]
    participants = []
    for p in profile.all_participants:
        writers = [
            {"topic": w.topic_ref}
            for pub in p.publishers
            for w in pub.data_writers
        ]
        readers = [
            {"topic": r.topic_ref}
            for sub in p.subscribers
            for r in sub.data_readers
        ]
        participants.append({"name": p.name, "writers": writers, "readers": readers})
    return {"topics": topics, "participants": participants}


# ── Request/Response models ──────────────────────────────────────────────────


class YamlImportBody(BaseModel):
    yaml_content: str


class SimulationCreate(BaseModel):
    config_yaml: str
    name: str | None = None


class RunRequest(BaseModel):
    timeout_override: float | None = None


class EventReportBatch(BaseModel):
    events: list[dict]


class RunCompletion(BaseModel):
    status: str
    stats: dict


# ── Helpers ──────────────────────────────────────────────────────────────────


def _sim_to_dict(sim: Simulation) -> dict:
    return {
        "id": str(sim.id),
        "name": sim.name,
        "description": sim.description,
        "config": sim.config,
        "created_at": sim.created_at.isoformat() if sim.created_at else None,
        "updated_at": sim.updated_at.isoformat() if sim.updated_at else None,
    }


def _run_to_dict(run: Run) -> dict:
    return {
        "id": str(run.id),
        "simulation_id": str(run.simulation_id) if run.simulation_id else None,
        "dds_profile_id": str(run.dds_profile_id) if run.dds_profile_id else None,
        "test_scenario_id": str(run.test_scenario_id) if run.test_scenario_id else None,
        "simulation_name": run.simulation_name,
        "status": run.status,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "duration_seconds": run.duration_seconds,
        "total_events": run.total_events,
        "error_count": run.error_count,
        "errors": run.errors,
        "summary": run.summary,
        "message_summary": run.message_summary,
        "config_snapshot": run.config_snapshot,
        "report": run.report,
    }


def _profile_to_dict(rec: DdsProfileRecord) -> dict:
    return {
        "id": str(rec.id),
        "name": rec.name,
        "description": rec.description,
        "s3_key": rec.s3_key,
        "has_xml": bool(rec.s3_key or rec.source_xml),
        "profile_data": rec.profile_data,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
        "updated_at": rec.updated_at.isoformat() if rec.updated_at else None,
    }


def _scenario_to_dict(rec: TestScenarioRecord) -> dict:
    return {
        "id": str(rec.id),
        "name": rec.name,
        "description": rec.description,
        "dds_profile_id": str(rec.dds_profile_id) if rec.dds_profile_id else None,
        "scenario_config": rec.scenario_config,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
        "updated_at": rec.updated_at.isoformat() if rec.updated_at else None,
    }


def _event_to_dict(event: RunEvent) -> dict:
    return {
        "id": event.id,
        "timestamp": event.timestamp.isoformat() if event.timestamp else None,
        "category": event.category,
        "severity": event.severity,
        "participant": event.participant,
        "topic": event.topic,
        "endpoint": event.endpoint,
        "message_seq": event.message_seq,
        "message": event.message,
        "detail": event.detail,
    }


# ── Simulations ──────────────────────────────────────────────────────────────


@app.get("/api/simulations")
async def list_simulations() -> list[dict]:
    async with async_session() as session:
        store = Store(session)
        sims = await store.list_simulations()
        return [_sim_to_dict(s) for s in sims]


@app.post("/api/simulations")
async def create_simulation(body: SimulationCreate) -> dict:
    try:
        data = yaml.safe_load(body.config_yaml)
        config = SimulationConfig(**data)
    except Exception as e:
        raise HTTPException(400, f"Invalid config: {e}")

    async with async_session() as session:
        store = Store(session)
        sim = await store.upsert_simulation(
            name=body.name or config.name,
            config=config.model_dump(mode="json"),
            description=config.description,
        )
        return _sim_to_dict(sim)


@app.post("/api/simulations/from-yaml")
async def import_yaml_simulation(body: YamlImportBody) -> dict:
    """Import a legacy YAML simulation config, auto-creating a DDS Profile + Simulation."""
    try:
        raw = yaml.safe_load(body.yaml_content)
        config = SimulationConfig(**raw)
    except Exception as e:
        raise HTTPException(400, f"Invalid YAML config: {e}")

    profile, scenario = build_from_legacy(config)

    async with async_session() as session:
        store = Store(session)

        # Create the DDS Profile
        profile_rec = await store.create_profile(
            name=f"{config.name}_profile",
            source_xml="",
            description=f"Auto-generated from YAML: {config.name}",
            profile_data=profile.model_dump(mode="json"),
        )

        # Create the Test Scenario linked to the profile
        scenario_rec = await store.create_scenario(
            name=scenario.name,
            description=scenario.description,
            dds_profile_id=profile_rec.id,
            scenario_config=scenario.model_dump(mode="json"),
        )

    return {
        "scenario": {
            "id": str(scenario_rec.id),
            "name": scenario_rec.name,
            "description": scenario_rec.description,
            "dds_profile_id": str(profile_rec.id),
            "profile_name": profile_rec.name,
        },
        "profile": {
            "id": str(profile_rec.id),
            "name": profile_rec.name,
        },
        "source": "yaml_import",
    }


@app.post("/api/simulations/upload")
async def upload_simulation(file: UploadFile) -> dict:
    raw = await file.read()
    yaml_content = raw.decode("utf-8")

    try:
        data = yaml.safe_load(yaml_content)
        config = SimulationConfig(**data)
    except Exception as e:
        raise HTTPException(400, f"Invalid config: {e}")

    async with async_session() as session:
        store = Store(session)
        sim = await store.upsert_simulation(
            name=config.name,
            config=config.model_dump(mode="json"),
            description=config.description,
        )
        return _sim_to_dict(sim)


@app.get("/api/simulations/{name}")
async def get_simulation(name: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        sim = await store.get_simulation(name)
        if not sim:
            raise HTTPException(404, f"Simulation '{name}' not found")
        return _sim_to_dict(sim)


@app.delete("/api/simulations/{name}")
async def delete_simulation(name: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        deleted = await store.delete_simulation(name)
        if not deleted:
            raise HTTPException(404, f"Simulation '{name}' not found")
        return {"name": name, "status": "deleted"}


# ── Run execution ────────────────────────────────────────────────────────────


@app.post("/api/simulations/{name}/run")
async def start_run(name: str, req: RunRequest | None = None) -> dict:
    async with async_session() as session:
        store = Store(session)
        sim = await store.get_simulation(name)
        if not sim:
            raise HTTPException(404, f"Simulation '{name}' not found")

        try:
            config = SimulationConfig(**sim.config)
        except Exception as e:
            raise HTTPException(400, f"Failed to load config: {e}")

        if req and req.timeout_override:
            config.timeout_seconds = req.timeout_override

        run_uuid = str(uuid.uuid4())
        _active_runs[run_uuid] = {
            "status": "running",
            "simulation_name": name,
            "simulation_id": str(sim.id),
            "config": config,
            "config_snapshot": sim.config,
            "broadcaster": WsBroadcaster(),
            "result": None,
            "db_run_id": None,
        }

    asyncio.create_task(_execute_run(run_uuid))

    return {"run_id": run_uuid, "status": "running", "simulation_name": name}


async def _execute_run(run_uuid: str) -> None:
    run_state = _active_runs[run_uuid]
    config: SimulationConfig = run_state["config"]
    runner = SimulationRunner(config)

    broadcaster: WsBroadcaster = run_state["broadcaster"]

    def broadcast_event(event: SimulationEvent) -> None:
        event_data = json.dumps(
            {
                "type": "event",
                "event": {
                    "timestamp": event.timestamp.isoformat(),
                    "category": event.category.value,
                    "severity": event.severity.value,
                    "participant": event.participant,
                    "topic": event.topic,
                    "endpoint": event.endpoint,
                    "message_seq": event.message_seq,
                    "message": event.message,
                    "detail": event.detail,
                },
            },
            default=str,
        )
        broadcaster.broadcast(event_data)

    runner.tracker.on_event(broadcast_event)

    try:
        result = await runner.run()
        run_state["result"] = result
        run_state["status"] = result.status.value

        # Persist to DB
        async with async_session() as session:
            store = Store(session)
            db_run = await store.save_run(
                result,
                simulation_id=uuid.UUID(run_state["simulation_id"]),
                config_snapshot=run_state["config_snapshot"],
            )
            run_state["db_run_id"] = str(db_run.id)

        # Broadcast completion
        completion_msg = json.dumps(
            {
                "type": "completed",
                "status": result.status.value,
                "db_run_id": run_state["db_run_id"],
                "summary": result.tracker.summary(),
                "errors": result.errors,
                "duration_seconds": round(result.duration_seconds, 3),
            },
            default=str,
        )
        broadcaster.broadcast(completion_msg)

    except Exception as e:
        run_state["status"] = "error"
        run_state["error"] = str(e)


@app.websocket("/api/runs/{run_id}/live")
async def run_live_ws(websocket: WebSocket, run_id: str) -> None:
    await websocket.accept()

    if run_id not in _active_runs:
        await websocket.send_text(
            json.dumps({"type": "error", "message": "Run not found"})
        )
        await websocket.close()
        return

    run_state = _active_runs[run_id]
    broadcaster: WsBroadcaster = run_state["broadcaster"]
    broadcaster.add_client(websocket)

    # Send init message with config so the client can render the graph
    init_msg = json.dumps(
        {
            "type": "init",
            "simulation_name": run_state.get("simulation_name", ""),
            "config": run_state.get("config_snapshot", {}),
            "status": run_state["status"],
        },
        default=str,
    )
    await websocket.send_text(init_msg)

    if run_state["status"] != "running":
        result = run_state.get("result")
        report = run_state.get("report")
        if result:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "completed",
                        "status": result.status.value,
                        "db_run_id": run_state.get("db_run_id"),
                        "summary": result.tracker.summary(),
                        "errors": result.errors,
                        "duration_seconds": round(result.duration_seconds, 3),
                    },
                    default=str,
                )
            )
        elif report:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "completed",
                        "status": report.status,
                        "db_run_id": run_state.get("db_run_id"),
                        "report": report.model_dump(mode="json"),
                        "duration_seconds": round(report.duration_seconds, 3),
                        "errors": report.errors,
                    },
                    default=str,
                )
            )

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        broadcaster.remove_client(websocket)


# ── Event reporting (for distributed runners) ────────────────────────────────


@app.post("/api/events/report")
async def report_events(batch: EventReportBatch) -> dict:
    """Receive events from distributed runners."""
    for event_data in batch.events:
        run_id = event_data.get("run_id")
        if run_id and run_id in _active_runs:
            run_state = _active_runs[run_id]
            msg = json.dumps({"type": "event", "event": event_data}, default=str)
            run_state["broadcaster"].broadcast(msg)
    return {"received": len(batch.events)}


@app.post("/api/runs/{run_id}/complete")
async def complete_run(run_id: str, body: RunCompletion) -> dict:
    """Mark a distributed run as complete."""
    if run_id in _active_runs:
        _active_runs[run_id]["status"] = body.status
    return {"status": body.status}


# ── Run history ──────────────────────────────────────────────────────────────


@app.get("/api/runs")
async def list_runs(
    simulation_name: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    async with async_session() as session:
        store = Store(session)
        runs = await store.list_runs(
            simulation_name=simulation_name, status=status, limit=limit
        )
        return [_run_to_dict(r) for r in runs]


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    # Check if this is an in-memory active run UUID and resolve to DB id
    lookup_id = run_id
    if run_id in _active_runs:
        db_id = _active_runs[run_id].get("db_run_id")
        if db_id:
            lookup_id = db_id

    async with async_session() as session:
        store = Store(session)
        run = await store.get_run(uuid.UUID(lookup_id))
        if not run:
            raise HTTPException(404, f"Run {run_id} not found")
        return _run_to_dict(run)


@app.get("/api/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    category: str | None = None,
    severity: str | None = None,
    topic: str | None = None,
    limit: int = 5000,
) -> list[dict]:
    lookup_id = run_id
    if run_id in _active_runs:
        db_id = _active_runs[run_id].get("db_run_id")
        if db_id:
            lookup_id = db_id

    async with async_session() as session:
        store = Store(session)
        events = await store.get_run_events(
            uuid.UUID(lookup_id),
            category=category,
            severity=severity,
            topic=topic,
            limit=limit,
        )
        return [_event_to_dict(e) for e in events]


# ── Stats ────────────────────────────────────────────────────────────────────


@app.get("/api/stats")
async def get_stats(simulation_name: str | None = None) -> dict:
    async with async_session() as session:
        store = Store(session)
        status_counts = await store.get_run_stats(simulation_name)
        sim_count = await store.count_simulations()

    total = sum(status_counts.values())
    passed = status_counts.get("passed", 0)

    return {
        "total_runs": total,
        "passed": passed,
        "failed": status_counts.get("failed", 0),
        "errors": status_counts.get("error", 0),
        "timeouts": status_counts.get("timeout", 0),
        "pass_rate": round((passed / total * 100), 1) if total > 0 else 0,
        "total_simulations": sim_count,
    }


# ── DDS Profiles ─────────────────────────────────────────────────────────────


class ProfileUpload(BaseModel):
    name: str
    xml_content: str
    description: str = ""


@app.get("/api/profiles")
async def list_profiles() -> list[dict]:
    async with async_session() as session:
        store = Store(session)
        profiles = await store.list_profiles()
        return [_profile_to_dict(p) for p in profiles]


@app.post("/api/profiles")
async def create_profile(body: ProfileUpload) -> dict:
    try:
        profile = parse_xml(body.xml_content)
    except Exception as e:
        raise HTTPException(400, f"Invalid XML: {e}")

    profile.name = body.name
    warnings = validate_profile(profile)

    # Store XML in S3
    storage = get_storage()
    s3_key = storage.generate_key(f"{body.name}.xml")
    storage.upload(s3_key, body.xml_content.encode("utf-8"))

    async with async_session() as session:
        store = Store(session)
        rec = await store.create_profile(
            name=body.name,
            source_xml=body.xml_content,
            profile_data=profile.model_dump(mode="json"),
            description=body.description,
            s3_key=s3_key,
        )
        result = _profile_to_dict(rec)
        result["validation_warnings"] = [{"severity": i.severity.value, "message": i.message, "location": i.location} for i in warnings.issues]
        return result


@app.post("/api/profiles/upload")
async def upload_profile_xml(file: UploadFile, name: str | None = None) -> dict:
    raw = await file.read()
    xml_content = raw.decode("utf-8")

    try:
        profile = parse_xml(xml_content)
    except Exception as e:
        raise HTTPException(400, f"Invalid XML: {e}")

    profile_name = name or file.filename or "unnamed_profile"
    profile.name = profile_name
    warnings = validate_profile(profile)

    # Store XML in S3
    storage = get_storage()
    s3_key = storage.generate_key(file.filename or f"{profile_name}.xml")
    storage.upload(s3_key, raw)

    async with async_session() as session:
        store = Store(session)
        rec = await store.create_profile(
            name=profile_name,
            source_xml=xml_content,
            profile_data=profile.model_dump(mode="json"),
            s3_key=s3_key,
        )
        result = _profile_to_dict(rec)
        result["validation_warnings"] = [{"severity": i.severity.value, "message": i.message, "location": i.location} for i in warnings.issues]
        return result


@app.get("/api/profiles/{profile_id}")
async def get_profile(profile_id: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_profile(uuid.UUID(profile_id))
        if not rec:
            raise HTTPException(404, f"Profile {profile_id} not found")
        return _profile_to_dict(rec)


@app.get("/api/profiles/{profile_id}/xml")
async def get_profile_xml(profile_id: str) -> dict:
    """Fetch the raw XML for a profile from S3 (or legacy source_xml)."""
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_profile(uuid.UUID(profile_id))
        if not rec:
            raise HTTPException(404, f"Profile {profile_id} not found")

    # Try S3 first, fall back to inline source_xml
    if rec.s3_key:
        try:
            storage = get_storage()
            data = storage.download(rec.s3_key)
            return {"xml": data.decode("utf-8"), "source": "s3"}
        except KeyError:
            pass

    if rec.source_xml:
        return {"xml": rec.source_xml, "source": "inline"}

    raise HTTPException(404, "No XML content available for this profile")


@app.get("/api/profiles/{profile_id}/topology")
async def get_profile_topology(profile_id: str) -> dict:
    """Return the profile's DDS topology for visualization."""
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_profile(uuid.UUID(profile_id))
        if not rec:
            raise HTTPException(404, f"Profile {profile_id} not found")

    profile = DdsProfile(**rec.profile_data)
    participants = []
    for p in profile.all_participants:
        writers = []
        for pub in p.publishers:
            for w in pub.data_writers:
                writers.append({"name": w.name, "topic": w.topic_ref})
        readers = []
        for sub in p.subscribers:
            for r in sub.data_readers:
                readers.append({"name": r.name, "topic": r.topic_ref})
        domain = profile.resolve_domain(p.domain_ref)
        participants.append({
            "name": p.name,
            "domain_id": domain.domain_id if domain else 0,
            "domain_ref": p.domain_ref,
            "writers": writers,
            "readers": readers,
        })

    topics = [
        {"name": t.name, "type_ref": t.register_type_ref}
        for t in profile.all_topics
    ]

    return {
        "participants": participants,
        "topics": topics,
        "domains": [
            {"name": d.name, "domain_id": d.domain_id}
            for d in profile.all_domains
        ],
    }


@app.post("/api/profiles/{profile_id}/validate")
async def validate_profile_endpoint(profile_id: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_profile(uuid.UUID(profile_id))
        if not rec:
            raise HTTPException(404, f"Profile {profile_id} not found")

    profile = DdsProfile(**rec.profile_data)
    warnings = validate_profile(profile)
    return {
        "valid": warnings.valid,
        "warnings": [{"severity": i.severity.value, "message": i.message, "location": i.location} for i in warnings.issues],
    }


@app.delete("/api/profiles/{profile_id}")
async def delete_profile(profile_id: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_profile(uuid.UUID(profile_id))
        if not rec:
            raise HTTPException(404, f"Profile {profile_id} not found")

        # Clean up S3
        if rec.s3_key:
            try:
                get_storage().delete(rec.s3_key)
            except Exception:
                pass

        deleted = await store.delete_profile(uuid.UUID(profile_id))
        if not deleted:
            raise HTTPException(404, f"Profile {profile_id} not found")
        return {"id": profile_id, "status": "deleted"}


# ── Test Scenarios ───────────────────────────────────────────────────────────


class ScenarioCreate(BaseModel):
    name: str
    description: str = ""
    dds_profile_id: str | None = None
    scenario_config: dict


class ScenarioUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    scenario_config: dict | None = None


@app.get("/api/scenarios")
async def list_scenarios() -> list[dict]:
    async with async_session() as session:
        store = Store(session)
        scenarios = await store.list_scenarios()
        return [_scenario_to_dict(s) for s in scenarios]


@app.post("/api/scenarios")
async def create_scenario(body: ScenarioCreate) -> dict:
    # Validate that scenario_config is a valid TestScenario
    try:
        TestScenario(**body.scenario_config)
    except Exception as e:
        raise HTTPException(400, f"Invalid scenario config: {e}")

    profile_id = uuid.UUID(body.dds_profile_id) if body.dds_profile_id else None

    async with async_session() as session:
        store = Store(session)
        rec = await store.create_scenario(
            name=body.name,
            scenario_config=body.scenario_config,
            dds_profile_id=profile_id,
            description=body.description,
        )
        return _scenario_to_dict(rec)


@app.get("/api/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_scenario(uuid.UUID(scenario_id))
        if not rec:
            raise HTTPException(404, f"Scenario {scenario_id} not found")
        return _scenario_to_dict(rec)


@app.put("/api/scenarios/{scenario_id}")
async def update_scenario(scenario_id: str, body: ScenarioUpdate) -> dict:
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_scenario(uuid.UUID(scenario_id))
        if not rec:
            raise HTTPException(404, f"Scenario {scenario_id} not found")

        config = body.scenario_config or rec.scenario_config
        kwargs = {}
        if body.name:
            kwargs["name"] = body.name
        if body.description is not None:
            kwargs["description"] = body.description

        updated = await store.update_scenario(
            uuid.UUID(scenario_id), config, **kwargs
        )
        return _scenario_to_dict(updated)


@app.delete("/api/scenarios/{scenario_id}")
async def delete_scenario(scenario_id: str) -> dict:
    async with async_session() as session:
        store = Store(session)
        deleted = await store.delete_scenario(uuid.UUID(scenario_id))
        if not deleted:
            raise HTTPException(404, f"Scenario {scenario_id} not found")
        return {"id": scenario_id, "status": "deleted"}


@app.post("/api/scenarios/{scenario_id}/run")
async def run_scenario(scenario_id: str) -> dict:
    """Execute a test scenario against its associated DDS profile."""
    async with async_session() as session:
        store = Store(session)
        scenario_rec = await store.get_scenario(uuid.UUID(scenario_id))
        if not scenario_rec:
            raise HTTPException(404, f"Scenario {scenario_id} not found")

        if not scenario_rec.dds_profile_id:
            raise HTTPException(400, "Scenario has no associated DDS profile")

        profile_rec = await store.get_profile(scenario_rec.dds_profile_id)
        if not profile_rec:
            raise HTTPException(404, "Associated DDS profile not found")

    profile = DdsProfile(**profile_rec.profile_data)
    scenario = TestScenario(**scenario_rec.scenario_config)

    config_snapshot = _build_config_snapshot(profile)
    run_uuid = str(uuid.uuid4())
    _active_runs[run_uuid] = {
        "status": "running",
        "simulation_name": scenario.name,
        "scenario_id": str(scenario_rec.id),
        "profile_id": str(profile_rec.id),
        "config_snapshot": config_snapshot,
        "broadcaster": WsBroadcaster(),
        "result": None,
        "report": None,
        "db_run_id": None,
    }

    asyncio.create_task(
        _execute_scenario_run(run_uuid, profile, scenario, profile_rec, scenario_rec, config_snapshot)
    )

    return {
        "run_id": run_uuid,
        "status": "running",
        "scenario_name": scenario.name,
        "scenario_id": str(scenario_rec.id),
        "profile_id": str(profile_rec.id),
    }


# ── Scenario Templates ───────────────────────────────────────────────────────


@app.get("/api/templates")
async def get_templates() -> list[dict]:
    """Return available scenario template definitions."""
    return list_templates()


class GenerateScenarioBody(BaseModel):
    template: str
    name: str | None = None


@app.post("/api/profiles/{profile_id}/generate-scenario")
async def generate_scenario_from_profile(profile_id: str, body: GenerateScenarioBody) -> dict:
    """Generate a TestScenario from a profile using a template. Returns JSON for review."""
    async with async_session() as session:
        store = Store(session)
        rec = await store.get_profile(uuid.UUID(profile_id))
        if not rec:
            raise HTTPException(404, f"Profile {profile_id} not found")

    profile = DdsProfile(**rec.profile_data)
    try:
        scenario = generate_scenario(profile, body.template, body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))

    return {
        "scenario": scenario.model_dump(mode="json"),
        "template": body.template,
        "profile_id": profile_id,
        "profile_name": rec.name,
    }


# ── Scenario Execution ──────────────────────────────────────────────────────


async def _execute_scenario_run(
    run_uuid: str,
    profile: DdsProfile,
    scenario: TestScenario,
    profile_rec: DdsProfileRecord,
    scenario_rec: TestScenarioRecord,
    config_snapshot: dict | None = None,
) -> None:
    run_state = _active_runs[run_uuid]
    executor = ScenarioExecutor(profile, scenario)
    broadcaster: WsBroadcaster = run_state["broadcaster"]

    # Create the DB run record up-front
    db_run_id: str | None = None
    try:
        async with async_session() as session:
            store = Store(session)
            db_run = await store.create_scenario_run(
                scenario_name=scenario.name,
                profile_id=profile_rec.id,
                scenario_id=scenario_rec.id,
                config_snapshot=config_snapshot or {},
            )
            db_run_id = str(db_run.id)
            run_state["db_run_id"] = db_run_id
    except Exception as e:
        run_state["status"] = "error"
        run_state["error"] = f"Failed to create run record: {e}"
        return

    def broadcast_event(event: SimulationEvent) -> None:
        event_data = json.dumps(
            {
                "type": "event",
                "event": {
                    "timestamp": event.timestamp.isoformat(),
                    "category": event.category.value,
                    "severity": event.severity.value,
                    "participant": event.participant,
                    "topic": event.topic,
                    "endpoint": event.endpoint,
                    "message_seq": event.message_seq,
                    "message": event.message,
                    "detail": event.detail,
                },
            },
            default=str,
        )
        broadcaster.broadcast(event_data)

    executor.tracker.on_event(broadcast_event)

    try:
        report = await executor.run()
        run_state["report"] = report
        run_state["status"] = report.status

        # Persist results to DB
        async with async_session() as session:
            store = Store(session)
            await store.update_scenario_run(
                run_id=uuid.UUID(db_run_id),
                status=report.status,
                report=report.model_dump(mode="json"),
                errors=report.errors,
                duration_seconds=report.duration_seconds,
                total_events=executor.tracker.total_events,
                error_count=executor.tracker.error_count,
                summary=executor.tracker.summary(),
                events=list(executor.tracker.events),
            )

        # Broadcast completion
        completion_msg = json.dumps(
            {
                "type": "completed",
                "status": report.status,
                "db_run_id": db_run_id,
                "report": report.model_dump(mode="json"),
                "duration_seconds": round(report.duration_seconds, 3),
                "errors": report.errors,
                "summary": executor.tracker.summary(),
            },
            default=str,
        )
        broadcaster.broadcast(completion_msg)

    except Exception as e:
        run_state["status"] = "error"
        run_state["error"] = str(e)
        # Persist error to DB
        if db_run_id:
            try:
                async with async_session() as session:
                    store = Store(session)
                    await store.update_scenario_run(
                        run_id=uuid.UUID(db_run_id),
                        status="error",
                        errors=[str(e)],
                    )
            except Exception:
                pass


# ── Active runs ──────────────────────────────────────────────────────────────


@app.get("/api/active-runs")
async def get_active_runs() -> list[dict]:
    return [
        {
            "run_id": rid,
            "simulation_name": state.get("simulation_name", ""),
            "status": state["status"],
        }
        for rid, state in _active_runs.items()
        if state["status"] == "running"
    ]
