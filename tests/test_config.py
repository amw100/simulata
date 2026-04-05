"""Tests for configuration loading and validation."""

import tempfile
from pathlib import Path

from simulata.config import (
    QosProfile,
    ReliabilityKind,
    SimulationConfig,
    TopicConfig,
)


class TestSimulationConfig:
    def test_from_yaml_roundtrip(self):
        """Config should survive a YAML save/load roundtrip."""
        config = SimulationConfig(
            name="roundtrip_test",
            description="Test roundtrip",
            topics=[
                TopicConfig(
                    name="TestTopic",
                    qos=QosProfile(reliability=ReliabilityKind.RELIABLE),
                )
            ],
            participants=[],
        )

        with tempfile.NamedTemporaryFile(suffix=".yaml", delete=False) as f:
            tmp_path = f.name

        try:
            config.to_yaml(tmp_path)
            loaded = SimulationConfig.from_yaml(tmp_path)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

        assert loaded.name == config.name
        assert loaded.description == config.description
        assert len(loaded.topics) == 1
        assert loaded.topics[0].name == "TestTopic"

    def test_defaults(self):
        """Config should have sensible defaults."""
        config = SimulationConfig(name="defaults_test")
        assert config.domain_id == 0
        assert config.timeout_seconds == 30.0
        assert config.allow_message_loss is False
        assert config.max_acceptable_loss_percent == 0.0

    def test_qos_defaults(self):
        """QoS profile should default to reliable/volatile."""
        qos = QosProfile()
        assert qos.reliability == ReliabilityKind.RELIABLE
        assert qos.history_depth == 1
