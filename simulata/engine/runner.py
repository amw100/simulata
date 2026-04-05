"""Simulation runner - orchestrates a full simulation execution."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from simulata.config import SimulationConfig
from simulata.events.tracker import EventTracker
from simulata.events.types import EventCategory, SimulationEvent

from .participant import SimulatedParticipant
from .transport import SimulatedTransport, Transport


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    TIMEOUT = "timeout"


@dataclass
class RunResult:
    """Complete results from a simulation run."""

    simulation_name: str
    status: RunStatus
    started_at: datetime
    finished_at: datetime
    duration_seconds: float
    tracker: EventTracker
    errors: list[str] = field(default_factory=list)
    message_summary: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.status == RunStatus.PASSED

    def to_dict(self) -> dict:
        summary = self.tracker.summary()
        return {
            "simulation_name": self.simulation_name,
            "status": self.status.value,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "duration_seconds": round(self.duration_seconds, 3),
            "errors": self.errors,
            "event_summary": summary,
            "message_summary": self.message_summary,
        }


class SimulationRunner:
    """Executes a simulation configuration and collects results."""

    def __init__(
        self,
        config: SimulationConfig,
        transport: Transport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport or SimulatedTransport()
        self.tracker = EventTracker()
        self._participants: list[SimulatedParticipant] = []

    async def run(self) -> RunResult:
        """Execute the simulation and return results."""
        started_at = datetime.now(timezone.utc)
        start_time = time.monotonic()
        errors: list[str] = []

        self.tracker.record(
            SimulationEvent(
                category=EventCategory.SIMULATION_STARTED,
                message=f"Simulation '{self.config.name}' started",
                detail={"config": self.config.model_dump()},
            )
        )

        try:
            # Build topic QoS map from config
            topic_qos_map = {t.name: t.qos for t in self.config.topics}

            # Phase 1: Create all participants and their endpoints
            for pc in self.config.participants:
                participant = SimulatedParticipant(
                    pc, self._transport, self.tracker, topic_qos_map=topic_qos_map
                )
                participant.create_endpoints()
                self._participants.append(participant)

            # Phase 2: Run all writers concurrently with a timeout
            writer_tasks = []
            for p in self._participants:
                if p.writers:
                    writer_tasks.append(p.run_writers())

            if writer_tasks:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*writer_tasks),
                        timeout=self.config.timeout_seconds,
                    )
                except asyncio.TimeoutError:
                    errors.append(
                        f"Simulation timed out after {self.config.timeout_seconds}s"
                    )
                    self.tracker.record(
                        SimulationEvent(
                            category=EventCategory.ERROR,
                            message=f"Timeout after {self.config.timeout_seconds}s",
                        )
                    )

            # Phase 3: Analyze results
            status, analysis_errors = self._analyze_results()
            errors.extend(analysis_errors)

        except Exception as e:
            status = RunStatus.ERROR
            errors.append(f"Simulation error: {e}")
            self.tracker.record(
                SimulationEvent(
                    category=EventCategory.SIMULATION_FAILED,
                    message=f"Simulation failed: {e}",
                    detail={"error": str(e)},
                )
            )
        finally:
            # Cleanup
            for p in self._participants:
                p.destroy()
            self._transport.shutdown()

        finished_at = datetime.now(timezone.utc)
        duration = time.monotonic() - start_time

        self.tracker.record(
            SimulationEvent(
                category=EventCategory.SIMULATION_COMPLETED,
                message=f"Simulation '{self.config.name}' completed: {status.value}",
                detail={"status": status.value, "duration": duration},
            )
        )

        return RunResult(
            simulation_name=self.config.name,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration,
            tracker=self.tracker,
            errors=errors,
            message_summary=self.tracker.summary().get("topic_stats", {}),
        )

    def _analyze_results(self) -> tuple[RunStatus, list[str]]:
        """Analyze tracker data to determine pass/fail."""
        errors: list[str] = []
        topic_stats = self.tracker.get_all_topic_stats()

        # Check for incompatible QoS events
        incompat = self.tracker.get_incompatible_qos_events()
        if incompat:
            errors.append(
                f"{len(incompat)} incompatible QoS event(s) detected"
            )
            for e in incompat:
                errors.append(f"  - {e.message}")

        # Check message loss per topic
        for topic, stats in topic_stats.items():
            if topic == "__global__":
                continue

            if stats.sent > 0 and stats.received < stats.sent:
                lost = stats.sent - stats.received
                loss_pct = (lost / stats.sent) * 100

                if not self.config.allow_message_loss:
                    errors.append(
                        f"Topic '{topic}': {lost}/{stats.sent} messages lost "
                        f"({loss_pct:.1f}%)"
                    )
                elif loss_pct > self.config.max_acceptable_loss_percent:
                    errors.append(
                        f"Topic '{topic}': loss {loss_pct:.1f}% exceeds max "
                        f"{self.config.max_acceptable_loss_percent}%"
                    )

        # Check for general errors
        error_events = self.tracker.get_errors()
        non_loss_errors = [
            e
            for e in error_events
            if e.category
            not in (
                EventCategory.MESSAGE_LOST,
                EventCategory.INCOMPATIBLE_QOS_OFFERED,
                EventCategory.INCOMPATIBLE_QOS_REQUESTED,
            )
        ]
        if non_loss_errors:
            errors.append(f"{len(non_loss_errors)} error event(s) recorded")

        if errors:
            # Check if it was a timeout
            timeout_errors = [e for e in errors if "timed out" in e.lower()]
            if timeout_errors:
                return RunStatus.TIMEOUT, errors
            return RunStatus.FAILED, errors

        return RunStatus.PASSED, []
