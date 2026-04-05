"""Stress and edge-case tests for ScenarioExecutor and EventTracker."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from simulata.dds_profile.parser import parse_xml
from simulata.engine.transport import SimulatedTransport
from simulata.events.tracker import EventTracker
from simulata.events.types import EventCategory, EventSeverity, SimulationEvent
from simulata.scenario.executor import ScenarioExecutor
from simulata.scenario.models import (
    ActionType,
    AssertionType,
    PhaseType,
    TestAction,
    TestAssertion,
    TestPhase,
    TestScenario,
)
from simulata.scenario.templates import generate_scenario

FIXTURES = Path(__file__).parent / "fixtures"


def _load_multi_domain_profile():
    xml_text = (FIXTURES / "multi_domain.xml").read_text()
    return parse_xml(xml_text)


class TestStressScenario:
    """Tests that exercise high message volumes via ScenarioExecutor."""

    @pytest.mark.asyncio
    async def test_stress_scenario_completes(self):
        """Stress-like scenario (100 msgs/writer) should complete without crash."""
        profile = _load_multi_domain_profile()
        scenario = generate_scenario(profile, "stress_test", name="stress_100")
        # Override to 100 msgs instead of 1000 to keep test fast
        for phase in scenario.phases:
            for action in phase.actions:
                if action.type == ActionType.SEND_MESSAGES:
                    action.params["count"] = 100

        executor = ScenarioExecutor(profile, scenario)
        report = await asyncio.wait_for(executor.run(), timeout=15.0)
        assert report.status != "error", f"Errors: {report.errors}"

    @pytest.mark.asyncio
    async def test_stress_event_count(self):
        """After stress run, event count and topic stats should be accurate."""
        profile = _load_multi_domain_profile()
        scenario = generate_scenario(profile, "basic_connectivity")
        # 10 msgs per writer (default for basic_connectivity)

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()

        # multi_domain has 4 writers total (2 nav + 2 weapon)
        # Each sends 10 → expect 40 sent total across topics
        all_stats = executor.tracker.get_all_topic_stats()
        total_sent = sum(
            s.sent for topic, s in all_stats.items() if topic != "__global__"
        )
        assert total_sent == 40

        # Tracker total_events should be > 0
        assert executor.tracker.total_events > 0

    @pytest.mark.asyncio
    async def test_stress_assertions_pass(self):
        """Basic connectivity scenario should pass all default assertions."""
        profile = _load_multi_domain_profile()
        scenario = generate_scenario(profile, "basic_connectivity")

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert report.status == "passed", f"Failures: {report.errors}"
        assert report.assertion_fail_count == 0

    @pytest.mark.asyncio
    async def test_high_volume_transport(self):
        """Direct transport: 1 writer + 1 reader, 5000 samples, all delivered."""
        from simulata.config import QosProfile, ReliabilityKind
        from simulata.engine.transport import DdsSample, TransportListener

        transport = SimulatedTransport()
        received: list[DdsSample] = []

        class ReaderListener(TransportListener):
            def on_data_available(self, reader_id: str, sample: DdsSample) -> None:
                received.append(sample)

        qos = QosProfile(reliability=ReliabilityKind.RELIABLE)
        w_listener = ReaderListener()  # unused callbacks are no-ops
        r_listener = ReaderListener()

        transport.create_writer("w1", "HighVolTopic", qos, w_listener)
        transport.create_reader("r1", "HighVolTopic", qos, r_listener)

        for i in range(5000):
            transport.write("w1", DdsSample(topic="HighVolTopic", sequence_number=i, writer_id="w1", payload={"seq": i}))

        assert len(received) == 5000
        transport.shutdown()

    @pytest.mark.asyncio
    async def test_phase_timeout(self):
        """Phase with short timeout should report timeout error."""
        profile = _load_multi_domain_profile()
        scenario = TestScenario(
            name="timeout_test",
            timeout_seconds=10.0,
            phases=[
                TestPhase(
                    name="setup",
                    phase_type=PhaseType.SETUP,
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="NavComputer",
                        ),
                    ],
                ),
                TestPhase(
                    name="slow_phase",
                    phase_type=PhaseType.TEST,
                    duration_seconds=0.5,
                    actions=[
                        TestAction(
                            type=ActionType.WAIT,
                            params={"seconds": 5.0},
                        ),
                    ],
                ),
            ],
            assertions=[],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert any("timed out" in e.lower() for e in report.errors)

    @pytest.mark.asyncio
    async def test_send_messages_no_writers_logs_warning(self, caplog):
        """Sending to a reader-only participant should warn, not crash."""
        profile = _load_multi_domain_profile()
        scenario = TestScenario(
            name="no_writer_test",
            phases=[
                TestPhase(
                    name="setup",
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="DisplayConsole",
                        ),
                    ],
                ),
                TestPhase(
                    name="test",
                    actions=[
                        TestAction(
                            type=ActionType.SEND_MESSAGES,
                            participant_ref="DisplayConsole",
                            params={"topic": "NavPosition", "count": 5},
                        ),
                    ],
                ),
            ],
            assertions=[],
        )

        import logging
        with caplog.at_level(logging.WARNING, logger="simulata.scenario.executor"):
            executor = ScenarioExecutor(profile, scenario)
            report = await executor.run()

        assert report.status != "error" or not any("crash" in e.lower() for e in report.errors)
        assert any("no writers" in r.message.lower() for r in caplog.records)


    @pytest.mark.asyncio
    async def test_stress_with_async_transport(self):
        """Stress scenario with async transport (latency_ms=5) should complete."""
        profile = _load_multi_domain_profile()
        scenario = generate_scenario(profile, "basic_connectivity")
        # Set transport latency on scenario
        scenario.transport_latency_ms = 5.0
        scenario.transport_jitter_ms = 2.0

        executor = ScenarioExecutor(profile, scenario)
        report = await asyncio.wait_for(executor.run(), timeout=30.0)
        assert report.status != "error", f"Errors: {report.errors}"

        # All topics should have stats
        assert len(report.topic_stats) > 0
        for topic, stats in report.topic_stats.items():
            assert stats["sent"] > 0


class TestEventTrackerBounded:
    """Test bounded deque behavior of EventTracker."""

    def test_bounded_tracker_limits_events(self):
        """EventTracker(max_events=100) should retain at most 100 events."""
        tracker = EventTracker(max_events=100)
        for i in range(500):
            tracker.record(
                SimulationEvent(
                    category=EventCategory.MESSAGE_SENT,
                    topic="TestTopic",
                    message=f"msg {i}",
                )
            )

        assert len(tracker.get_all_events()) <= 100
        assert tracker.total_events == 500

        # Stats should still reflect all 500
        stats = tracker.get_topic_stats("TestTopic")
        assert stats.sent == 500

    def test_default_tracker_retains_all(self):
        """Default EventTracker retains events within its 50k limit."""
        tracker = EventTracker()
        for i in range(50):
            tracker.record(
                SimulationEvent(
                    category=EventCategory.MESSAGE_RECEIVED,
                    topic="SmallTopic",
                    message=f"msg {i}",
                )
            )

        assert len(tracker.get_all_events()) == 50
        assert tracker.total_events == 50
