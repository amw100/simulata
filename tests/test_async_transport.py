"""Tests for async delivery mode in SimulatedTransport."""

import asyncio
import time

import pytest

from simulata.config import QosProfile, ReliabilityKind
from simulata.engine.transport import DdsSample, SimulatedTransport, TransportListener


class RecordingListener(TransportListener):
    def __init__(self):
        self.received_samples = []
        self.receive_times = []
        self.matched_subscriptions = []

    def on_subscription_matched(self, reader_id, writer_id, topic, current_count):
        self.matched_subscriptions.append(reader_id)

    def on_data_available(self, reader_id, sample):
        self.received_samples.append(sample)
        self.receive_times.append(time.monotonic())


def make_qos(**kwargs) -> QosProfile:
    return QosProfile(**kwargs)


class TestAsyncTransport:
    @pytest.mark.asyncio
    async def test_async_delivery_with_latency(self):
        """Messages should be delivered with measurable delay when latency > 0."""
        transport = SimulatedTransport(latency_ms=20)
        w_listener = RecordingListener()
        r_listener = RecordingListener()
        qos = make_qos()

        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        start = time.monotonic()
        for i in range(5):
            sample = DdsSample(topic="TopicA", sequence_number=i, writer_id="w1", payload={"i": i})
            transport.write("w1", sample)

        # Wait for delivery
        await transport.drain()

        assert len(r_listener.received_samples) == 5
        # First delivery should have taken at least ~20ms
        elapsed = r_listener.receive_times[0] - start
        assert elapsed >= 0.015, f"Expected >= 15ms delay, got {elapsed*1000:.1f}ms"

        transport.shutdown()

    @pytest.mark.asyncio
    async def test_async_delivery_ordering(self):
        """Messages should arrive in order per reader."""
        transport = SimulatedTransport(latency_ms=5)
        w_listener = RecordingListener()
        r_listener = RecordingListener()
        qos = make_qos()

        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        for i in range(20):
            sample = DdsSample(topic="TopicA", sequence_number=i, writer_id="w1", payload={"seq": i})
            transport.write("w1", sample)

        await transport.drain()

        assert len(r_listener.received_samples) == 20
        for i, s in enumerate(r_listener.received_samples):
            assert s.sequence_number == i, f"Expected seq {i}, got {s.sequence_number}"

        transport.shutdown()

    def test_zero_latency_is_synchronous(self):
        """With latency_ms=0, delivery should be synchronous (inline)."""
        transport = SimulatedTransport(latency_ms=0)
        w_listener = RecordingListener()
        r_listener = RecordingListener()
        qos = make_qos()

        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        sample = DdsSample(topic="TopicA", sequence_number=0, writer_id="w1", payload={"x": 1})
        transport.write("w1", sample)

        # Should be delivered immediately, no await needed
        assert len(r_listener.received_samples) == 1
        assert r_listener.received_samples[0].payload == {"x": 1}

        transport.shutdown()

    @pytest.mark.asyncio
    async def test_async_delivery_with_jitter(self):
        """Messages should be delivered with latency + jitter."""
        transport = SimulatedTransport(latency_ms=10, latency_jitter_ms=5)
        w_listener = RecordingListener()
        r_listener = RecordingListener()
        qos = make_qos()

        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        for i in range(10):
            sample = DdsSample(topic="TopicA", sequence_number=i, writer_id="w1", payload={})
            transport.write("w1", sample)

        await transport.drain()

        assert len(r_listener.received_samples) == 10
        transport.shutdown()

    @pytest.mark.asyncio
    async def test_async_multiple_readers(self):
        """Each reader should get its own delivery queue and receive all messages."""
        transport = SimulatedTransport(latency_ms=5)
        w_listener = RecordingListener()
        r1_listener = RecordingListener()
        r2_listener = RecordingListener()
        qos = make_qos()

        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r1_listener)
        transport.create_reader("r2", "TopicA", qos, r2_listener)

        for i in range(10):
            sample = DdsSample(topic="TopicA", sequence_number=i, writer_id="w1", payload={})
            transport.write("w1", sample)

        await transport.drain()

        assert len(r1_listener.received_samples) == 10
        assert len(r2_listener.received_samples) == 10

        transport.shutdown()

    @pytest.mark.asyncio
    async def test_destroy_reader_cancels_delivery(self):
        """Destroying a reader should cancel its delivery task."""
        transport = SimulatedTransport(latency_ms=50)
        w_listener = RecordingListener()
        r_listener = RecordingListener()
        qos = make_qos()

        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        for i in range(5):
            sample = DdsSample(topic="TopicA", sequence_number=i, writer_id="w1", payload={})
            transport.write("w1", sample)

        # Destroy reader before delivery completes
        transport.destroy_reader("r1")

        assert "r1" not in transport._delivery_queues
        assert "r1" not in transport._delivery_tasks

        transport.shutdown()
