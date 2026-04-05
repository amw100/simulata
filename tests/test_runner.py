"""Tests for the simulation runner."""

import asyncio

import pytest

from simulata.config import (
    ParticipantConfig,
    QosProfile,
    ReaderConfig,
    ReliabilityKind,
    SimulationConfig,
    TopicConfig,
    WriterConfig,
)
from simulata.engine.runner import RunStatus, SimulationRunner
from simulata.events.types import EventCategory


def make_basic_config(**overrides) -> SimulationConfig:
    defaults = dict(
        name="test_sim",
        topics=[TopicConfig(name="TestTopic")],
        participants=[
            ParticipantConfig(
                name="pub",
                writers=[
                    WriterConfig(topic="TestTopic", message_count=10, send_interval_ms=0)
                ],
            ),
            ParticipantConfig(
                name="sub",
                readers=[ReaderConfig(topic="TestTopic")],
            ),
        ],
        timeout_seconds=5.0,
    )
    defaults.update(overrides)
    return SimulationConfig(**defaults)


class TestSimulationRunner:
    def test_basic_pass(self):
        """A basic compatible pub/sub should pass with zero loss."""
        config = make_basic_config()
        runner = SimulationRunner(config)
        result = asyncio.run(runner.run())

        assert result.status == RunStatus.PASSED
        assert result.passed
        assert len(result.errors) == 0

        # Check message stats
        stats = result.tracker.get_all_topic_stats()
        assert "TestTopic" in stats
        assert stats["TestTopic"].sent == 10
        assert stats["TestTopic"].received == 10
        assert stats["TestTopic"].loss_percent == 0.0

    def test_subscription_matched_events(self):
        """Should record subscription and publication matched events."""
        config = make_basic_config()
        runner = SimulationRunner(config)
        result = asyncio.run(runner.run())

        matched = result.tracker.get_subscription_matched_events()
        assert len(matched) > 0

    def test_qos_mismatch_detected(self):
        """Incompatible QoS should be detected and reported."""
        config = SimulationConfig(
            name="qos_test",
            topics=[
                TopicConfig(
                    name="MismatchTopic",
                    qos=QosProfile(reliability=ReliabilityKind.BEST_EFFORT),
                )
            ],
            participants=[
                ParticipantConfig(
                    name="writer",
                    writers=[
                        WriterConfig(
                            topic="MismatchTopic",
                            message_count=5,
                            send_interval_ms=0,
                        )
                    ],
                ),
                ParticipantConfig(
                    name="reader",
                    readers=[
                        ReaderConfig(
                            topic="MismatchTopic",
                            qos_override=QosProfile(
                                reliability=ReliabilityKind.RELIABLE
                            ),
                        )
                    ],
                ),
            ],
            timeout_seconds=5.0,
            allow_message_loss=True,
            max_acceptable_loss_percent=100.0,
        )

        runner = SimulationRunner(config)
        result = asyncio.run(runner.run())

        incompat = result.tracker.get_incompatible_qos_events()
        assert len(incompat) > 0

    def test_multi_topic_routing(self):
        """Messages on different topics should not cross-contaminate."""
        config = SimulationConfig(
            name="multi_topic_test",
            topics=[
                TopicConfig(name="TopicA"),
                TopicConfig(name="TopicB"),
            ],
            participants=[
                ParticipantConfig(
                    name="pub_a",
                    writers=[
                        WriterConfig(topic="TopicA", message_count=10, send_interval_ms=0)
                    ],
                ),
                ParticipantConfig(
                    name="pub_b",
                    writers=[
                        WriterConfig(topic="TopicB", message_count=10, send_interval_ms=0)
                    ],
                ),
                ParticipantConfig(
                    name="sub_a",
                    readers=[ReaderConfig(topic="TopicA")],
                ),
                ParticipantConfig(
                    name="sub_b",
                    readers=[ReaderConfig(topic="TopicB")],
                ),
            ],
            timeout_seconds=5.0,
        )

        runner = SimulationRunner(config)
        result = asyncio.run(runner.run())

        assert result.status == RunStatus.PASSED
        stats = result.tracker.get_all_topic_stats()
        assert stats["TopicA"].sent == 10
        assert stats["TopicA"].received == 10
        assert stats["TopicB"].sent == 10
        assert stats["TopicB"].received == 10

    def test_multiple_subscribers_per_topic(self):
        """Multiple readers on the same topic should each receive all messages."""
        config = SimulationConfig(
            name="fan_out_test",
            topics=[TopicConfig(name="Shared")],
            participants=[
                ParticipantConfig(
                    name="pub",
                    writers=[
                        WriterConfig(topic="Shared", message_count=10, send_interval_ms=0)
                    ],
                ),
                ParticipantConfig(
                    name="sub1",
                    readers=[ReaderConfig(topic="Shared")],
                ),
                ParticipantConfig(
                    name="sub2",
                    readers=[ReaderConfig(topic="Shared")],
                ),
            ],
            timeout_seconds=5.0,
        )

        runner = SimulationRunner(config)
        result = asyncio.run(runner.run())

        assert result.status == RunStatus.PASSED
        stats = result.tracker.get_all_topic_stats()
        # 10 sent, 20 received (10 per reader)
        assert stats["Shared"].sent == 10
        assert stats["Shared"].received == 20

    def test_event_log_completeness(self):
        """Run should log participant/endpoint lifecycle events."""
        config = make_basic_config()
        runner = SimulationRunner(config)
        result = asyncio.run(runner.run())

        categories = {e.category for e in result.tracker.events}
        assert EventCategory.SIMULATION_STARTED in categories
        assert EventCategory.SIMULATION_COMPLETED in categories
        assert EventCategory.PARTICIPANT_CREATED in categories
        assert EventCategory.WRITER_CREATED in categories
        assert EventCategory.READER_CREATED in categories
        assert EventCategory.MESSAGE_SENT in categories
        assert EventCategory.MESSAGE_RECEIVED in categories
