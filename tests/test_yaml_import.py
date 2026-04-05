"""Tests for YAML import via build_from_legacy."""

import yaml

from simulata.config import SimulationConfig
from simulata.scenario.builder import build_from_legacy


BASIC_YAML = """\
name: basic_pubsub
description: Basic publish-subscribe test.
domain_id: 0
timeout_seconds: 10.0
allow_message_loss: false

topics:
  - name: SensorData
    domain_id: 0
    fields:
      - name: sensor_id
        type: int32
      - name: temperature
        type: float64
    qos:
      reliability: reliable
      durability: volatile
      history_kind: keep_last
      history_depth: 1

participants:
  - name: sensor_publisher
    domain_id: 0
    writers:
      - topic: SensorData
        message_count: 100
        send_interval_ms: 5

  - name: sensor_subscriber
    domain_id: 0
    readers:
      - topic: SensorData
"""


MULTI_TOPIC_YAML = """\
name: multi_topic
description: Multi-topic test with 2 topics and 3 participants.
domain_id: 0
timeout_seconds: 15.0
allow_message_loss: true
max_acceptable_loss_percent: 5.0

topics:
  - name: TopicA
    domain_id: 0
    fields:
      - name: value
        type: float64
    qos:
      reliability: reliable
      durability: volatile
  - name: TopicB
    domain_id: 0
    fields:
      - name: id
        type: int32
    qos:
      reliability: best_effort
      durability: volatile

participants:
  - name: pub_a
    domain_id: 0
    writers:
      - topic: TopicA
        message_count: 50
  - name: pub_b
    domain_id: 0
    writers:
      - topic: TopicB
        message_count: 50
  - name: subscriber
    domain_id: 0
    readers:
      - topic: TopicA
      - topic: TopicB
"""


class TestYamlImport:
    def test_basic_yaml_creates_profile_and_scenario(self):
        """Parsing basic YAML should produce a valid profile + scenario."""
        raw = yaml.safe_load(BASIC_YAML)
        config = SimulationConfig(**raw)
        profile, scenario = build_from_legacy(config)

        # Profile checks
        assert profile.name == "basic_pubsub"
        participants = profile.all_participants
        assert len(participants) == 2
        assert {p.name for p in participants} == {"sensor_publisher", "sensor_subscriber"}

        # Topics
        topics = profile.all_topics
        assert len(topics) == 1
        assert topics[0].name == "SensorData"

        # Scenario checks
        assert scenario.name == "basic_pubsub_scenario"
        assert len(scenario.phases) == 3  # setup, test, teardown
        assert scenario.timeout_seconds == 10.0

        # Assertions should include delivery_complete (allow_message_loss=false)
        assertion_types = [a.type.value for a in scenario.assertions]
        assert "delivery_complete" in assertion_types
        assert "discovery_complete" in assertion_types

    def test_multi_topic_yaml(self):
        """Multi-topic YAML should produce profile with multiple topics and participants."""
        raw = yaml.safe_load(MULTI_TOPIC_YAML)
        config = SimulationConfig(**raw)
        profile, scenario = build_from_legacy(config)

        assert len(profile.all_topics) == 2
        assert len(profile.all_participants) == 3

        # Should have max_loss_percent assertion (allow_message_loss=true)
        assertion_types = [a.type.value for a in scenario.assertions]
        assert "max_loss_percent" in assertion_types
        assert "delivery_complete" not in assertion_types

    def test_scenario_phases_have_correct_actions(self):
        """Setup should start all participants, test should send messages."""
        raw = yaml.safe_load(BASIC_YAML)
        config = SimulationConfig(**raw)
        _, scenario = build_from_legacy(config)

        setup = scenario.phases[0]
        test = scenario.phases[1]
        teardown = scenario.phases[2]

        assert setup.phase_type.value == "setup"
        assert all(a.type.value == "start_participant" for a in setup.actions)
        assert len(setup.actions) == 2  # 2 participants

        assert test.phase_type.value == "test"
        assert all(a.type.value == "send_messages" for a in test.actions)
        assert len(test.actions) == 1  # only publisher has writers

        assert teardown.phase_type.value == "teardown"
        assert all(a.type.value == "stop_participant" for a in teardown.actions)

    def test_invalid_yaml_raises(self):
        """Invalid YAML (missing required fields) should raise validation error."""
        raw = yaml.safe_load("name: incomplete\ndomain_id: 0")
        try:
            SimulationConfig(**raw)
            assert False, "Should have raised"
        except Exception:
            pass  # Expected — missing topics/participants

    def test_profile_qos_mapping(self):
        """QoS from YAML should be correctly mapped to profile QoS definitions."""
        raw = yaml.safe_load(BASIC_YAML)
        config = SimulationConfig(**raw)
        profile, _ = build_from_legacy(config)

        # Should have a QoS library with the topic QoS
        assert len(profile.qos_libraries) == 1
        qos_lib = profile.qos_libraries[0]
        assert len(qos_lib.profiles) == 1
        qos_profile = qos_lib.profiles[0]
        assert qos_profile.name == "SensorData_qos"
        assert qos_profile.datawriter_qos is not None
        assert qos_profile.datawriter_qos.reliability_kind == "RELIABLE_RELIABILITY_QOS"
