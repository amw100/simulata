"""Tests for the simulated DDS transport layer."""

from simulata.config import DurabilityKind, QosProfile, ReliabilityKind
from simulata.engine.transport import DdsSample, SimulatedTransport, TransportListener


class RecordingListener(TransportListener):
    """Test listener that records all callback invocations."""

    def __init__(self):
        self.matched_subscriptions = []
        self.matched_publications = []
        self.incompatible_qos = []
        self.received_samples = []
        self.lost_samples = []

    def on_subscription_matched(self, reader_id, writer_id, topic, current_count):
        self.matched_subscriptions.append(
            {"reader": reader_id, "writer": writer_id, "topic": topic, "count": current_count}
        )

    def on_publication_matched(self, writer_id, reader_id, topic, current_count):
        self.matched_publications.append(
            {"writer": writer_id, "reader": reader_id, "topic": topic, "count": current_count}
        )

    def on_incompatible_qos(self, endpoint_id, topic, policy_name, offered, requested):
        self.incompatible_qos.append(
            {"endpoint": endpoint_id, "topic": topic, "policy": policy_name}
        )

    def on_data_available(self, reader_id, sample):
        self.received_samples.append({"reader": reader_id, "sample": sample})

    def on_sample_lost(self, reader_id, topic, total_count, reason):
        self.lost_samples.append(
            {"reader": reader_id, "topic": topic, "count": total_count}
        )


def make_qos(**kwargs) -> QosProfile:
    return QosProfile(**kwargs)


class TestSimulatedTransport:
    def test_compatible_matching(self):
        """Writer and reader with compatible QoS should match."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        qos = make_qos(reliability=ReliabilityKind.RELIABLE)
        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        assert len(r_listener.matched_subscriptions) == 1
        assert r_listener.matched_subscriptions[0]["writer"] == "w1"
        assert len(w_listener.matched_publications) == 1

    def test_incompatible_reliability(self):
        """BEST_EFFORT writer + RELIABLE reader should trigger incompatible QoS."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        w_qos = make_qos(reliability=ReliabilityKind.BEST_EFFORT)
        r_qos = make_qos(reliability=ReliabilityKind.RELIABLE)

        transport.create_writer("w1", "TopicA", w_qos, w_listener)
        transport.create_reader("r1", "TopicA", r_qos, r_listener)

        assert len(r_listener.matched_subscriptions) == 0
        assert len(w_listener.incompatible_qos) == 1
        assert w_listener.incompatible_qos[0]["policy"] == "reliability"

    def test_incompatible_durability(self):
        """Writer with lower durability than reader should be incompatible."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        w_qos = make_qos(durability=DurabilityKind.VOLATILE)
        r_qos = make_qos(durability=DurabilityKind.TRANSIENT_LOCAL)

        transport.create_writer("w1", "TopicA", w_qos, w_listener)
        transport.create_reader("r1", "TopicA", r_qos, r_listener)

        assert len(r_listener.matched_subscriptions) == 0
        assert len(w_listener.incompatible_qos) == 1
        assert w_listener.incompatible_qos[0]["policy"] == "durability"

    def test_data_delivery(self):
        """Samples written should be delivered to matched readers."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        qos = make_qos()
        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)

        sample = DdsSample(
            topic="TopicA", sequence_number=1, writer_id="w1", payload={"val": 42}
        )
        transport.write("w1", sample)

        assert len(r_listener.received_samples) == 1
        assert r_listener.received_samples[0]["sample"].payload == {"val": 42}

    def test_no_delivery_on_incompatible(self):
        """Samples should NOT be delivered to incompatible readers."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        w_qos = make_qos(reliability=ReliabilityKind.BEST_EFFORT)
        r_qos = make_qos(reliability=ReliabilityKind.RELIABLE)

        transport.create_writer("w1", "TopicA", w_qos, w_listener)
        transport.create_reader("r1", "TopicA", r_qos, r_listener)

        sample = DdsSample(
            topic="TopicA", sequence_number=1, writer_id="w1", payload={"val": 1}
        )
        transport.write("w1", sample)

        assert len(r_listener.received_samples) == 0

    def test_multiple_readers(self):
        """Multiple compatible readers should all receive samples."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r1_listener = RecordingListener()
        r2_listener = RecordingListener()

        qos = make_qos()
        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r1_listener)
        transport.create_reader("r2", "TopicA", qos, r2_listener)

        sample = DdsSample(
            topic="TopicA", sequence_number=1, writer_id="w1", payload={"x": 1}
        )
        transport.write("w1", sample)

        assert len(r1_listener.received_samples) == 1
        assert len(r2_listener.received_samples) == 1

    def test_topic_isolation(self):
        """Readers on different topics should not receive each other's samples."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        qos = make_qos()
        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicB", qos, r_listener)

        sample = DdsSample(
            topic="TopicA", sequence_number=1, writer_id="w1", payload={}
        )
        transport.write("w1", sample)

        assert len(r_listener.received_samples) == 0

    def test_destroy_writer(self):
        """Destroying a writer should remove it from the topic."""
        transport = SimulatedTransport()
        w_listener = RecordingListener()
        r_listener = RecordingListener()

        qos = make_qos()
        transport.create_writer("w1", "TopicA", qos, w_listener)
        transport.create_reader("r1", "TopicA", qos, r_listener)
        transport.destroy_writer("w1")

        sample = DdsSample(
            topic="TopicA", sequence_number=1, writer_id="w1", payload={}
        )
        transport.write("w1", sample)

        assert len(r_listener.received_samples) == 0
