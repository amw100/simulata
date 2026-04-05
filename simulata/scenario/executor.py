"""Phase-aware scenario executor.

Takes a DdsProfile + TestScenario, creates participants via the engine,
executes phases/actions in order, evaluates assertions, and produces a RunReport.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from simulata.config import ParticipantConfig, QosProfile, ReaderConfig, WriterConfig
from simulata.dds_profile.mapper import resolve_reader_qos, resolve_writer_qos
from simulata.dds_profile.models import DdsProfile
from simulata.engine.participant import SimulatedParticipant
from simulata.engine.transport import SimulatedTransport, Transport
from simulata.events.tracker import EventTracker
from simulata.events.types import EventCategory, SimulationEvent

from .assertions import evaluate_all
from .models import (
    ActionType,
    RunReport,
    TestAction,
    TestPhase,
    TestScenario,
)

logger = logging.getLogger(__name__)


def _build_participant_config(
    profile: DdsProfile,
    participant_name: str,
) -> ParticipantConfig:
    """Convert a DdsProfile participant into an engine ParticipantConfig."""
    pdef = None
    for p in profile.all_participants:
        if p.name == participant_name:
            pdef = p
            break
    if pdef is None:
        raise ValueError(f"Participant '{participant_name}' not found in DDS profile")

    # Resolve domain ID
    domain = profile.resolve_domain(pdef.domain_ref)
    domain_id = domain.domain_id if domain else 0

    # Build writer configs
    writers: list[WriterConfig] = []
    for pub in pdef.publishers:
        for w in pub.data_writers:
            qos = resolve_writer_qos(profile, participant_name, w.name)
            writers.append(
                WriterConfig(
                    topic=w.topic_ref,
                    qos_override=qos,
                    message_count=0,  # controlled by scenario actions
                    send_interval_ms=0,
                )
            )

    # Build reader configs
    readers: list[ReaderConfig] = []
    for sub in pdef.subscribers:
        for r in sub.data_readers:
            qos = resolve_reader_qos(profile, participant_name, r.name)
            readers.append(
                ReaderConfig(
                    topic=r.topic_ref,
                    qos_override=qos,
                )
            )

    return ParticipantConfig(
        name=participant_name,
        domain_id=domain_id,
        writers=writers,
        readers=readers,
    )


class ScenarioExecutor:
    """Execute a TestScenario against a DdsProfile using the simulation engine."""

    def __init__(
        self,
        profile: DdsProfile,
        scenario: TestScenario,
        transport: Transport | None = None,
    ) -> None:
        self.profile = profile
        self.scenario = scenario
        self._transport = transport or SimulatedTransport(
            latency_ms=scenario.transport_latency_ms,
            latency_jitter_ms=scenario.transport_jitter_ms,
        )
        self.tracker = EventTracker()
        self._participants: dict[str, SimulatedParticipant] = {}
        self._started: set[str] = set()

    async def run(self) -> RunReport:
        """Execute the full scenario and return a structured report."""
        start = time.monotonic()
        started_at = datetime.now(timezone.utc)
        errors: list[str] = []

        self.tracker.record(
            SimulationEvent(
                category=EventCategory.SIMULATION_STARTED,
                message=f"Scenario '{self.scenario.name}' started",
            )
        )

        try:
            # Execute each phase within the overall timeout
            for phase in self.scenario.phases:
                await self._execute_phase(phase, errors)
            # Check deadline violations after all writes complete, before teardown,
            # so DEADLINE_MISSED events are in the tracker when assertions run.
            if hasattr(self._transport, "check_deadlines"):
                self._transport.check_deadlines()
        except asyncio.TimeoutError:
            errors.append(
                f"Scenario timed out after {self.scenario.timeout_seconds}s"
            )
        except Exception as e:
            errors.append(f"Scenario error: {e}")
            logger.exception("Scenario execution failed")
        finally:
            # Teardown all participants
            for name, participant in self._participants.items():
                try:
                    participant.destroy()
                except Exception:
                    pass
            self._transport.shutdown()

        duration = time.monotonic() - start

        self.tracker.record(
            SimulationEvent(
                category=EventCategory.SIMULATION_COMPLETED,
                message=f"Scenario '{self.scenario.name}' completed in {duration:.2f}s",
            )
        )

        # Evaluate assertions
        assertion_results = evaluate_all(self.scenario.assertions, self.tracker)
        all_passed = all(r.passed for r in assertion_results)

        # Build deployment health
        deployment_health = {}
        for name in self._participants:
            deployment_health[name] = {
                "initialized": name in self._started,
            }

        # Build topic stats
        raw_stats = self.tracker.get_all_topic_stats()
        topic_stats = {}
        for topic, stats in raw_stats.items():
            if topic == "__global__":
                continue
            topic_stats[topic] = {
                "sent": stats.sent,
                "received": stats.received,
                "lost": stats.lost,
                "loss_percent": round(stats.loss_percent, 2),
            }

        # Build QoS events summary
        matched_events = self.tracker.get_subscription_matched_events()
        incompat_events = self.tracker.get_incompatible_qos_events()
        qos_events = {
            "matched": [
                {"topic": e.topic, "endpoint": e.endpoint, "message": e.message}
                for e in matched_events
            ],
            "incompatible": [
                {"topic": e.topic, "endpoint": e.endpoint, "message": e.message}
                for e in incompat_events
            ],
        }

        # Discovery results
        discovery_results = {
            "matches_found": len(matched_events),
            "incompatible": len(incompat_events),
        }

        if errors:
            status = "error"
        elif not all_passed:
            status = "failed"
        else:
            status = "passed"

        return RunReport(
            status=status,
            duration_seconds=round(duration, 3),
            assertion_results=assertion_results,
            deployment_health=deployment_health,
            discovery_results=discovery_results,
            topic_stats=topic_stats,
            qos_events=qos_events,
            errors=errors,
        )

    async def _execute_phase(
        self, phase: TestPhase, errors: list[str]
    ) -> None:
        """Execute a single test phase."""
        self.tracker.record(
            SimulationEvent(
                category=EventCategory.SIMULATION_STARTED,
                message=f"Phase '{phase.name}' started",
                detail={"phase": phase.name, "phase_type": phase.phase_type.value},
            )
        )

        if phase.duration_seconds is not None:
            try:
                await asyncio.wait_for(
                    self._run_actions(phase.actions, errors),
                    timeout=phase.duration_seconds,
                )
            except asyncio.TimeoutError:
                errors.append(f"Phase '{phase.name}' timed out after {phase.duration_seconds}s")
        else:
            await self._run_actions(phase.actions, errors)

        self.tracker.record(
            SimulationEvent(
                category=EventCategory.SIMULATION_COMPLETED,
                message=f"Phase '{phase.name}' completed",
                detail={"phase": phase.name},
            )
        )

    async def _run_actions(
        self, actions: list[TestAction], errors: list[str]
    ) -> None:
        """Execute actions sequentially within a phase."""
        for action in actions:
            try:
                await self._dispatch_action(action)
            except Exception as e:
                errors.append(f"Action {action.type.value} failed: {e}")
                self.tracker.record(
                    SimulationEvent(
                        category=EventCategory.ERROR,
                        message=f"Action {action.type.value} failed: {e}",
                        detail={"action_type": action.type.value, "error": str(e)},
                    )
                )

    async def _dispatch_action(self, action: TestAction) -> None:
        """Dispatch a single action to its handler."""
        if action.type == ActionType.START_PARTICIPANT:
            await self._action_start_participant(action)
        elif action.type == ActionType.STOP_PARTICIPANT:
            await self._action_stop_participant(action)
        elif action.type == ActionType.SEND_MESSAGES:
            await self._action_send_messages(action)
        elif action.type == ActionType.WAIT:
            await self._action_wait(action)
        elif action.type == ActionType.VERIFY:
            pass  # assertions are evaluated at the end
        else:
            raise ValueError(f"Unknown action type: {action.type}")

    async def _action_start_participant(self, action: TestAction) -> None:
        """Create and start a participant (endpoints registered with transport)."""
        name = action.participant_ref
        if not name:
            raise ValueError("start_participant requires participant_ref")

        if name in self._started:
            logger.warning("Participant %s already started, skipping", name)
            return

        config = _build_participant_config(self.profile, name)
        participant = SimulatedParticipant(
            config, self._transport, self.tracker,
        )
        participant.create_endpoints()
        self._participants[name] = participant
        self._started.add(name)

    async def _action_stop_participant(self, action: TestAction) -> None:
        """Stop and destroy a running participant."""
        name = action.participant_ref
        if not name:
            raise ValueError("stop_participant requires participant_ref")

        participant = self._participants.pop(name, None)
        if participant:
            participant.destroy()
            self._started.discard(name)
        else:
            logger.warning("Participant %s not found for stop", name)

    async def _action_send_messages(self, action: TestAction) -> None:
        """Send messages from a participant's writer(s) concurrently."""
        name = action.participant_ref
        if not name:
            raise ValueError("send_messages requires participant_ref")

        participant = self._participants.get(name)
        if not participant:
            raise ValueError(f"Participant '{name}' not started")

        topic = action.params.get("topic")
        count = action.params.get("count", 10)
        interval_ms = action.params.get("interval_ms", 0)

        # Find matching writer(s) and publish concurrently
        async def _publish_writer(writer):
            original_count = writer.config.message_count
            original_interval = writer.config.send_interval_ms
            writer.config.message_count = count
            writer.config.send_interval_ms = interval_ms
            try:
                await writer.publish_all()
            finally:
                writer.config.message_count = original_count
                writer.config.send_interval_ms = original_interval

        tasks = []
        for writer in participant.writers:
            if topic and writer.config.topic != topic:
                continue
            tasks.append(_publish_writer(writer))

        if tasks:
            await asyncio.gather(*tasks)
            # Drain async delivery queues if transport has latency
            if hasattr(self._transport, 'drain'):
                await self._transport.drain()
        else:
            topic_msg = f" for topic '{topic}'" if topic else ""
            logger.warning(
                "Participant '%s' has no writers%s — send_messages is a no-op",
                name, topic_msg,
            )

    async def _action_wait(self, action: TestAction) -> None:
        """Wait for a specified duration."""
        seconds = action.params.get("seconds", 1.0)
        await asyncio.sleep(seconds)
