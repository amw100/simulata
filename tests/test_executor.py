"""Tests for the scenario executor."""

from __future__ import annotations

import asyncio

import pytest

from simulata.dds_profile.models import (
    DataReaderDef,
    DataWriterDef,
    DdsProfile,
    DomainDef,
    DomainLibrary,
    DomainParticipantLibrary,
    EndpointQos,
    ParticipantDef,
    PublisherDef,
    QosLibrary,
    QosProfileDef,
    RegisteredType,
    SubscriberDef,
    TopicDef,
    TypeDef,
    TypeMember,
)
from simulata.scenario.executor import ScenarioExecutor, _build_participant_config
from simulata.scenario.models import (
    ActionType,
    AssertionType,
    PhaseType,
    TestAction,
    TestAssertion,
    TestPhase,
    TestScenario,
)


def _make_simple_profile() -> DdsProfile:
    """Create a minimal DDS profile with one pub and one sub participant."""
    return DdsProfile(
        name="test_profile",
        qos_libraries=[
            QosLibrary(
                name="TestQos",
                profiles=[
                    QosProfileDef(
                        name="Reliable",
                        datawriter_qos=EndpointQos(
                            reliability_kind="RELIABLE_RELIABILITY_QOS",
                            durability_kind="VOLATILE_DURABILITY_QOS",
                        ),
                        datareader_qos=EndpointQos(
                            reliability_kind="RELIABLE_RELIABILITY_QOS",
                            durability_kind="VOLATILE_DURABILITY_QOS",
                        ),
                    )
                ],
            )
        ],
        type_definitions=[
            TypeDef(
                name="TestMsg",
                members=[TypeMember(name="value", type="long")],
            )
        ],
        domain_libraries=[
            DomainLibrary(
                name="TestDomains",
                domains=[
                    DomainDef(
                        name="TestDomain",
                        domain_id=0,
                        registered_types=[
                            RegisteredType(name="TestMsg", type_ref="TestMsg")
                        ],
                        topics=[
                            TopicDef(
                                name="TestTopic",
                                register_type_ref="TestMsg",
                                topic_qos_base_name="TestQos::Reliable",
                            )
                        ],
                    )
                ],
            )
        ],
        participant_libraries=[
            DomainParticipantLibrary(
                name="TestParticipants",
                participants=[
                    ParticipantDef(
                        name="Publisher",
                        domain_ref="TestDomains::TestDomain",
                        publishers=[
                            PublisherDef(
                                name="Pub",
                                data_writers=[
                                    DataWriterDef(
                                        name="Writer1",
                                        topic_ref="TestTopic",
                                        datawriter_qos=EndpointQos(
                                            base_name="TestQos::Reliable"
                                        ),
                                    )
                                ],
                            )
                        ],
                    ),
                    ParticipantDef(
                        name="Subscriber",
                        domain_ref="TestDomains::TestDomain",
                        subscribers=[
                            SubscriberDef(
                                name="Sub",
                                data_readers=[
                                    DataReaderDef(
                                        name="Reader1",
                                        topic_ref="TestTopic",
                                        datareader_qos=EndpointQos(
                                            base_name="TestQos::Reliable"
                                        ),
                                    )
                                ],
                            )
                        ],
                    ),
                ],
            )
        ],
    )


class TestBuildParticipantConfig:
    def test_builds_publisher(self):
        profile = _make_simple_profile()
        config = _build_participant_config(profile, "Publisher")
        assert config.name == "Publisher"
        assert config.domain_id == 0
        assert len(config.writers) == 1
        assert config.writers[0].topic == "TestTopic"
        assert len(config.readers) == 0

    def test_builds_subscriber(self):
        profile = _make_simple_profile()
        config = _build_participant_config(profile, "Subscriber")
        assert config.name == "Subscriber"
        assert len(config.readers) == 1
        assert config.readers[0].topic == "TestTopic"
        assert len(config.writers) == 0

    def test_unknown_participant_raises(self):
        profile = _make_simple_profile()
        with pytest.raises(ValueError, match="not found"):
            _build_participant_config(profile, "NonExistent")


class TestScenarioExecutor:
    @pytest.mark.asyncio
    async def test_simple_pubsub_scenario(self):
        """Start both participants, send messages, verify delivery."""
        profile = _make_simple_profile()
        scenario = TestScenario(
            name="basic_test",
            timeout_seconds=5.0,
            phases=[
                TestPhase(
                    name="setup",
                    phase_type=PhaseType.SETUP,
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="Subscriber",
                        ),
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="Publisher",
                        ),
                    ],
                ),
                TestPhase(
                    name="test",
                    phase_type=PhaseType.TEST,
                    actions=[
                        TestAction(
                            type=ActionType.SEND_MESSAGES,
                            participant_ref="Publisher",
                            params={"topic": "TestTopic", "count": 5},
                        ),
                    ],
                ),
            ],
            assertions=[
                TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
                TestAssertion(type=AssertionType.ALL_MATCHED),
                TestAssertion(type=AssertionType.NO_ERRORS),
            ],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = executor.run()
        if asyncio.iscoroutine(report):
            report = await report

        assert report.status == "passed"
        assert report.assertion_pass_count == 3
        assert report.assertion_fail_count == 0
        assert report.topic_stats["TestTopic"]["sent"] == 5
        assert report.topic_stats["TestTopic"]["received"] == 5
        assert len(report.deployment_health) == 2
        assert report.deployment_health["Publisher"]["initialized"] is True
        assert report.deployment_health["Subscriber"]["initialized"] is True

    @pytest.mark.asyncio
    async def test_stop_participant(self):
        """Start and stop a participant."""
        profile = _make_simple_profile()
        scenario = TestScenario(
            name="stop_test",
            phases=[
                TestPhase(
                    name="setup",
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="Publisher",
                        ),
                    ],
                ),
                TestPhase(
                    name="teardown",
                    actions=[
                        TestAction(
                            type=ActionType.STOP_PARTICIPANT,
                            participant_ref="Publisher",
                        ),
                    ],
                ),
            ],
            assertions=[],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert report.status == "passed"
        # Publisher was stopped so it's no longer in participants dict
        assert "Publisher" not in report.deployment_health

    @pytest.mark.asyncio
    async def test_wait_action(self):
        """Wait action should not error."""
        profile = _make_simple_profile()
        scenario = TestScenario(
            name="wait_test",
            phases=[
                TestPhase(
                    name="wait_phase",
                    actions=[
                        TestAction(
                            type=ActionType.WAIT,
                            params={"seconds": 0.01},
                        ),
                    ],
                ),
            ],
            assertions=[],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert report.status == "passed"
        assert len(report.errors) == 0

    @pytest.mark.asyncio
    async def test_failed_assertion(self):
        """Sending to a topic with no reader should fail delivery_complete."""
        profile = _make_simple_profile()
        scenario = TestScenario(
            name="fail_test",
            phases=[
                TestPhase(
                    name="setup",
                    actions=[
                        # Only start publisher, no subscriber
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="Publisher",
                        ),
                    ],
                ),
                TestPhase(
                    name="test",
                    actions=[
                        TestAction(
                            type=ActionType.SEND_MESSAGES,
                            participant_ref="Publisher",
                            params={"topic": "TestTopic", "count": 3},
                        ),
                    ],
                ),
            ],
            assertions=[
                TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            ],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert report.status == "failed"
        assert report.assertion_fail_count == 1

    @pytest.mark.asyncio
    async def test_invalid_participant_ref(self):
        """Starting a non-existent participant should record an error."""
        profile = _make_simple_profile()
        scenario = TestScenario(
            name="error_test",
            phases=[
                TestPhase(
                    name="setup",
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="DoesNotExist",
                        ),
                    ],
                ),
            ],
            assertions=[],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert report.status == "error"
        assert any("DoesNotExist" in e or "not found" in e for e in report.errors)

    @pytest.mark.asyncio
    async def test_qos_events_in_report(self):
        """Matched QoS events should appear in the report."""
        profile = _make_simple_profile()
        scenario = TestScenario(
            name="qos_test",
            phases=[
                TestPhase(
                    name="setup",
                    actions=[
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="Subscriber",
                        ),
                        TestAction(
                            type=ActionType.START_PARTICIPANT,
                            participant_ref="Publisher",
                        ),
                    ],
                ),
            ],
            assertions=[
                TestAssertion(type=AssertionType.ALL_MATCHED),
            ],
        )

        executor = ScenarioExecutor(profile, scenario)
        report = await executor.run()
        assert report.status == "passed"
        assert len(report.qos_events["matched"]) > 0
