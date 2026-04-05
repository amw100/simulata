"""Async PostgreSQL storage for simulation data."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from simulata.engine.runner import RunResult

from .models import DdsProfileRecord, Run, RunEvent, Simulation, TestScenarioRecord


class Store:
    """Async PostgreSQL store for simulations, runs, and events."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ── Simulation CRUD ──────────────────────────────────────────────────

    async def create_simulation(
        self, name: str, config: dict, description: str = ""
    ) -> Simulation:
        sim = Simulation(name=name, description=description, config=config)
        self._session.add(sim)
        await self._session.commit()
        await self._session.refresh(sim)
        return sim

    async def upsert_simulation(
        self, name: str, config: dict, description: str = ""
    ) -> Simulation:
        result = await self._session.execute(
            select(Simulation).where(Simulation.name == name)
        )
        existing = result.scalar_one_or_none()
        if existing:
            existing.config = config
            existing.description = description
            existing.updated_at = datetime.now(timezone.utc)
            await self._session.commit()
            await self._session.refresh(existing)
            return existing
        return await self.create_simulation(name, config, description)

    async def get_simulation(self, name: str) -> Simulation | None:
        result = await self._session.execute(
            select(Simulation).where(Simulation.name == name)
        )
        return result.scalar_one_or_none()

    async def get_simulation_by_id(self, sim_id: uuid.UUID) -> Simulation | None:
        result = await self._session.execute(
            select(Simulation).where(Simulation.id == sim_id)
        )
        return result.scalar_one_or_none()

    async def list_simulations(self) -> list[Simulation]:
        result = await self._session.execute(
            select(Simulation).order_by(Simulation.created_at.desc())
        )
        return list(result.scalars().all())

    async def delete_simulation(self, name: str) -> bool:
        result = await self._session.execute(
            delete(Simulation).where(Simulation.name == name)
        )
        await self._session.commit()
        return result.rowcount > 0

    # ── Run storage ──────────────────────────────────────────────────────

    async def save_run(
        self,
        result: RunResult,
        simulation_id: uuid.UUID,
        config_snapshot: dict | None = None,
        store_events: bool = True,
    ) -> Run:
        summary = result.tracker.summary()
        run = Run(
            simulation_id=simulation_id,
            simulation_name=result.simulation_name,
            status=result.status.value,
            started_at=result.started_at,
            finished_at=result.finished_at,
            duration_seconds=result.duration_seconds,
            total_events=result.tracker.total_events,
            error_count=result.tracker.error_count,
            errors=result.errors,
            summary=summary,
            message_summary=result.message_summary,
            config_snapshot=config_snapshot or {},
        )
        self._session.add(run)
        await self._session.flush()

        if store_events:
            for event in result.tracker.events:
                run_event = RunEvent(
                    run_id=run.id,
                    timestamp=event.timestamp,
                    category=event.category.value,
                    severity=event.severity.value,
                    participant=event.participant,
                    topic=event.topic,
                    endpoint=event.endpoint,
                    message_seq=event.message_seq,
                    message=event.message,
                    detail=event.detail,
                )
                self._session.add(run_event)

        await self._session.commit()
        await self._session.refresh(run)
        return run

    async def get_run(self, run_id: uuid.UUID) -> Run | None:
        result = await self._session.execute(select(Run).where(Run.id == run_id))
        return result.scalar_one_or_none()

    async def list_runs(
        self,
        simulation_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[Run]:
        query = select(Run)
        if simulation_name:
            query = query.where(Run.simulation_name == simulation_name)
        if status:
            query = query.where(Run.status == status)
        query = query.order_by(Run.started_at.desc()).limit(limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_run_events(
        self,
        run_id: uuid.UUID,
        category: str | None = None,
        severity: str | None = None,
        topic: str | None = None,
        limit: int = 5000,
    ) -> list[RunEvent]:
        query = select(RunEvent).where(RunEvent.run_id == run_id)
        if category:
            query = query.where(RunEvent.category == category)
        if severity:
            query = query.where(RunEvent.severity == severity)
        if topic:
            query = query.where(RunEvent.topic == topic)
        query = query.order_by(RunEvent.id.asc()).limit(limit)
        result = await self._session.execute(query)
        return list(result.scalars().all())

    async def get_run_stats(self, simulation_name: str | None = None) -> dict:
        query = select(Run.status, func.count(Run.id).label("count"))
        if simulation_name:
            query = query.where(Run.simulation_name == simulation_name)
        query = query.group_by(Run.status)
        result = await self._session.execute(query)
        return {row.status: row.count for row in result}

    async def count_simulations(self) -> int:
        result = await self._session.execute(
            select(func.count(Simulation.id))
        )
        return result.scalar_one()

    # ── Scenario Run storage ─────────────────────────────────────────

    async def create_scenario_run(
        self,
        scenario_name: str,
        profile_id: uuid.UUID,
        scenario_id: uuid.UUID,
        status: str = "running",
        config_snapshot: dict | None = None,
    ) -> Run:
        """Create a Run record for a scenario execution (no simulation)."""
        run = Run(
            simulation_id=None,
            dds_profile_id=profile_id,
            test_scenario_id=scenario_id,
            simulation_name=scenario_name,
            status=status,
            started_at=datetime.now(timezone.utc),
            duration_seconds=0.0,
            total_events=0,
            error_count=0,
            errors=[],
            summary={},
            message_summary={},
            config_snapshot=config_snapshot or {},
        )
        self._session.add(run)
        await self._session.commit()
        await self._session.refresh(run)
        return run

    async def update_scenario_run(
        self,
        run_id: uuid.UUID,
        status: str,
        report: dict | None = None,
        errors: list | None = None,
        duration_seconds: float = 0.0,
        total_events: int = 0,
        error_count: int = 0,
        summary: dict | None = None,
        message_summary: dict | None = None,
        events: list | None = None,
    ) -> Run | None:
        """Update a scenario run with results and optionally persist events."""
        run = await self.get_run(run_id)
        if not run:
            return None
        run.status = status
        run.finished_at = datetime.now(timezone.utc)
        run.duration_seconds = duration_seconds
        run.total_events = total_events
        run.error_count = error_count
        run.report = report
        if errors is not None:
            run.errors = errors
        if summary is not None:
            run.summary = summary
        if message_summary is not None:
            run.message_summary = message_summary

        # Persist individual events
        if events:
            for event in events:
                run_event = RunEvent(
                    run_id=run.id,
                    timestamp=event.timestamp,
                    category=event.category.value,
                    severity=event.severity.value,
                    participant=event.participant,
                    topic=event.topic,
                    endpoint=event.endpoint,
                    message_seq=event.message_seq,
                    message=event.message,
                    detail=event.detail,
                )
                self._session.add(run_event)

        await self._session.commit()
        await self._session.refresh(run)
        return run

    # ── DDS Profile CRUD ──────────────────────────────────────────────

    async def create_profile(
        self,
        name: str,
        source_xml: str,
        profile_data: dict,
        description: str = "",
        s3_key: str | None = None,
    ) -> DdsProfileRecord:
        record = DdsProfileRecord(
            name=name,
            description=description,
            source_xml=source_xml,
            s3_key=s3_key,
            profile_data=profile_data,
        )
        self._session.add(record)
        await self._session.commit()
        await self._session.refresh(record)
        return record

    async def get_profile(self, profile_id: uuid.UUID) -> DdsProfileRecord | None:
        result = await self._session.execute(
            select(DdsProfileRecord).where(DdsProfileRecord.id == profile_id)
        )
        return result.scalar_one_or_none()

    async def get_profile_by_name(self, name: str) -> DdsProfileRecord | None:
        result = await self._session.execute(
            select(DdsProfileRecord).where(DdsProfileRecord.name == name)
        )
        return result.scalar_one_or_none()

    async def list_profiles(self) -> list[DdsProfileRecord]:
        result = await self._session.execute(
            select(DdsProfileRecord).order_by(DdsProfileRecord.created_at.desc())
        )
        return list(result.scalars().all())

    async def delete_profile(self, profile_id: uuid.UUID) -> bool:
        result = await self._session.execute(
            delete(DdsProfileRecord).where(DdsProfileRecord.id == profile_id)
        )
        await self._session.commit()
        return result.rowcount > 0

    # ── Test Scenario CRUD ────────────────────────────────────────────

    async def create_scenario(
        self,
        name: str,
        scenario_config: dict,
        dds_profile_id: uuid.UUID | None = None,
        description: str = "",
    ) -> TestScenarioRecord:
        record = TestScenarioRecord(
            name=name,
            description=description,
            dds_profile_id=dds_profile_id,
            scenario_config=scenario_config,
        )
        self._session.add(record)
        await self._session.commit()
        await self._session.refresh(record)
        return record

    async def get_scenario(self, scenario_id: uuid.UUID) -> TestScenarioRecord | None:
        result = await self._session.execute(
            select(TestScenarioRecord).where(TestScenarioRecord.id == scenario_id)
        )
        return result.scalar_one_or_none()

    async def list_scenarios(self) -> list[TestScenarioRecord]:
        result = await self._session.execute(
            select(TestScenarioRecord).order_by(TestScenarioRecord.created_at.desc())
        )
        return list(result.scalars().all())

    async def update_scenario(
        self, scenario_id: uuid.UUID, scenario_config: dict, **kwargs: Any
    ) -> TestScenarioRecord | None:
        record = await self.get_scenario(scenario_id)
        if not record:
            return None
        record.scenario_config = scenario_config
        for key, value in kwargs.items():
            if hasattr(record, key):
                setattr(record, key, value)
        record.updated_at = datetime.now(timezone.utc)
        await self._session.commit()
        await self._session.refresh(record)
        return record

    async def delete_scenario(self, scenario_id: uuid.UUID) -> bool:
        result = await self._session.execute(
            delete(TestScenarioRecord).where(TestScenarioRecord.id == scenario_id)
        )
        await self._session.commit()
        return result.rowcount > 0
