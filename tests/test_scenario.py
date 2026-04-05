"""Tests for scenario models, assertions, and legacy builder."""

import asyncio

from simulata.config import (
    ParticipantConfig,
    QosProfile,
    ReaderConfig,
    ReliabilityKind,
    SimulationConfig,
    TopicConfig,
    TopicField,
    WriterConfig,
)
from simulata.events.tracker import EventTracker
from simulata.events.types import EventCategory, EventSeverity, SimulationEvent
from simulata.scenario.assertions import evaluate_all, evaluate_assertion
from simulata.scenario.builder import build_from_legacy
from simulata.scenario.models import (
    ActionType,
    AssertionType,
    PhaseType,
    RunReport,
    TestAction,
    TestAssertion,
    TestPhase,
    TestScenario,
)


class TestScenarioModels:
    def test_scenario_json_roundtrip(self):
        """Scenario should survive JSON serialization."""
        scenario = TestScenario(
            name="test_scenario",
            description="Test roundtrip",
            timeout_seconds=10.0,
            phases=[
                TestPhase(
                    name="setup",
                    phase_type=PhaseType.SETUP,
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="SensorNode",
                        )
                    ],
                ),
            ],
            assertions=[
                TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
                TestAssertion(
                    type=AssertionType.MAX_LOSS_PERCENT,
                    params={"threshold": 1.0},
                ),
            ],
        )

        json_data = scenario.model_dump(mode="json")
        restored = TestScenario(**json_data)

        assert restored.name == "test_scenario"
        assert len(restored.phases) == 1
        assert restored.phases[0].actions[0].type == ActionType.START_PARTICIPANT
        assert len(restored.assertions) == 2
        assert restored.assertions[1].params["threshold"] == 1.0

    def test_run_report_properties(self):
        from simulata.scenario.models import AssertionResult

        report = RunReport(
            status="failed",
            duration_seconds=5.2,
            assertion_results=[
                AssertionResult(passed=True, assertion_type="delivery_complete", scope="all", message="OK"),
                AssertionResult(passed=False, assertion_type="no_errors", scope="all", message="3 errors"),
                AssertionResult(passed=True, assertion_type="all_matched", scope="all", message="2 matches"),
            ],
        )
        assert report.passed is False
        assert report.assertion_pass_count == 2
        assert report.assertion_fail_count == 1


class TestAssertions:
    def _make_tracker_with_events(self, sent=10, received=10, lost=0, incompat=0):
        """Create a tracker with simulated events."""
        tracker = EventTracker()

        for i in range(sent):
            tracker.record(
                SimulationEvent(
                    category=EventCategory.MESSAGE_SENT,
                    severity=EventSeverity.DEBUG,
                    topic="TestTopic",
                    participant="writer1",
                    message_seq=i,
                    message=f"Sent msg {i}",
                )
            )

        for i in range(received):
            tracker.record(
                SimulationEvent(
                    category=EventCategory.MESSAGE_RECEIVED,
                    severity=EventSeverity.DEBUG,
                    topic="TestTopic",
                    participant="reader1",
                    message_seq=i,
                    message=f"Received msg {i}",
                )
            )

        for i in range(lost):
            tracker.record(
                SimulationEvent(
                    category=EventCategory.MESSAGE_LOST,
                    severity=EventSeverity.WARNING,
                    topic="TestTopic",
                    participant="reader1",
                    message=f"Lost msg",
                )
            )

        for i in range(incompat):
            tracker.record(
                SimulationEvent(
                    category=EventCategory.INCOMPATIBLE_QOS_OFFERED,
                    severity=EventSeverity.WARNING,
                    topic="TestTopic",
                    participant="writer1",
                    message="Incompatible",
                )
            )

        # Add a subscription match
        tracker.record(
            SimulationEvent(
                category=EventCategory.SUBSCRIPTION_MATCHED,
                severity=EventSeverity.INFO,
                topic="TestTopic",
                participant="reader1",
                message="Matched",
            )
        )

        return tracker

    def test_delivery_complete_pass(self):
        tracker = self._make_tracker_with_events(sent=10, received=10)
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            tracker,
        )
        assert result.passed is True
        assert "10/10" in result.message

    def test_delivery_complete_fail(self):
        tracker = self._make_tracker_with_events(sent=10, received=7)
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            tracker,
        )
        assert result.passed is False
        assert "7/10" in result.message

    def test_max_loss_percent_pass(self):
        tracker = self._make_tracker_with_events(sent=100, received=99, lost=1)
        result = evaluate_assertion(
            TestAssertion(
                type=AssertionType.MAX_LOSS_PERCENT,
                params={"threshold": 5.0},
            ),
            tracker,
        )
        assert result.passed is True

    def test_max_loss_percent_fail(self):
        tracker = self._make_tracker_with_events(sent=100, received=90, lost=10)
        result = evaluate_assertion(
            TestAssertion(
                type=AssertionType.MAX_LOSS_PERCENT,
                params={"threshold": 5.0},
            ),
            tracker,
        )
        assert result.passed is False

    def test_no_incompatible_qos_pass(self):
        tracker = self._make_tracker_with_events(incompat=0)
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.NO_INCOMPATIBLE_QOS),
            tracker,
        )
        assert result.passed is True

    def test_no_incompatible_qos_fail(self):
        tracker = self._make_tracker_with_events(incompat=2)
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.NO_INCOMPATIBLE_QOS),
            tracker,
        )
        assert result.passed is False

    def test_all_matched_pass(self):
        tracker = self._make_tracker_with_events()
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.ALL_MATCHED),
            tracker,
        )
        assert result.passed is True

    def test_no_errors_pass(self):
        tracker = self._make_tracker_with_events()
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.NO_ERRORS),
            tracker,
        )
        assert result.passed is True

    def test_no_errors_fail(self):
        tracker = self._make_tracker_with_events()
        tracker.record(
            SimulationEvent(
                category=EventCategory.ERROR,
                severity=EventSeverity.ERROR,
                message="Something failed",
            )
        )
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.NO_ERRORS),
            tracker,
        )
        assert result.passed is False

    def test_evaluate_all(self):
        tracker = self._make_tracker_with_events(sent=10, received=10)
        assertions = [
            TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            TestAssertion(type=AssertionType.NO_INCOMPATIBLE_QOS),
            TestAssertion(type=AssertionType.ALL_MATCHED),
        ]
        results = evaluate_all(assertions, tracker)
        assert len(results) == 3
        assert all(r.passed for r in results)

    def test_ordered_delivery_pass(self):
        tracker = self._make_tracker_with_events(sent=5, received=5)
        result = evaluate_assertion(
            TestAssertion(type=AssertionType.ORDERED_DELIVERY),
            tracker,
        )
        assert result.passed is True


class TestLegacyBuilder:
    def test_build_from_legacy(self):
        config = SimulationConfig(
            name="legacy_test",
            description="Test backward compat",
            domain_id=0,
            topics=[
                TopicConfig(
                    name="SensorData",
                    fields=[
                        TopicField(name="value", type="float64"),
                        TopicField(name="id", type="int32"),
                    ],
                    qos=QosProfile(reliability=ReliabilityKind.RELIABLE),
                )
            ],
            participants=[
                ParticipantConfig(
                    name="publisher",
                    writers=[WriterConfig(topic="SensorData", message_count=50, send_interval_ms=10)],
                ),
                ParticipantConfig(
                    name="subscriber",
                    readers=[ReaderConfig(topic="SensorData")],
                ),
            ],
            timeout_seconds=10.0,
            allow_message_loss=False,
        )

        profile, scenario = build_from_legacy(config)

        # Check profile
        assert profile.name == "legacy_test"
        assert len(profile.all_participants) == 2
        assert len(profile.all_topics) == 1
        assert profile.all_topics[0].name == "SensorData"
        assert len(profile.type_definitions) == 1
        assert profile.type_definitions[0].name == "SensorData"
        assert len(profile.type_definitions[0].members) == 2

        # Check writers and readers
        assert len(profile.all_writers) == 1
        assert len(profile.all_readers) == 1

        # Check scenario
        assert scenario.name == "legacy_test_scenario"
        assert scenario.timeout_seconds == 10.0
        assert len(scenario.phases) == 3
        assert scenario.phases[0].phase_type == PhaseType.SETUP
        assert scenario.phases[1].phase_type == PhaseType.TEST
        assert scenario.phases[2].phase_type == PhaseType.TEARDOWN

        # Setup phase should start both participants
        assert len(scenario.phases[0].actions) == 2
        assert all(a.type == ActionType.START_PARTICIPANT for a in scenario.phases[0].actions)

        # Test phase should have send_messages action
        test_actions = scenario.phases[1].actions
        assert len(test_actions) == 1
        assert test_actions[0].type == ActionType.SEND_MESSAGES
        assert test_actions[0].params["topic"] == "SensorData"
        assert test_actions[0].params["count"] == 50

        # Assertions should include delivery_complete (since allow_message_loss=False)
        assertion_types = {a.type for a in scenario.assertions}
        assert AssertionType.DELIVERY_COMPLETE in assertion_types
        assert AssertionType.DISCOVERY_COMPLETE in assertion_types

    def test_build_with_message_loss_allowed(self):
        config = SimulationConfig(
            name="loss_test",
            topics=[TopicConfig(name="T1")],
            participants=[
                ParticipantConfig(name="p1", writers=[WriterConfig(topic="T1")]),
            ],
            allow_message_loss=True,
            max_acceptable_loss_percent=5.0,
        )

        _, scenario = build_from_legacy(config)

        assertion_types = {a.type for a in scenario.assertions}
        assert AssertionType.MAX_LOSS_PERCENT in assertion_types
        assert AssertionType.DELIVERY_COMPLETE not in assertion_types

        loss_assertion = next(a for a in scenario.assertions if a.type == AssertionType.MAX_LOSS_PERCENT)
        assert loss_assertion.params["threshold"] == 5.0