"""Build DdsProfile and TestScenario from legacy SimulationConfig YAML.

Provides backward compatibility so existing YAML configs still work.
"""

from __future__ import annotations

from simulata.config import SimulationConfig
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
from simulata.scenario.models import (
    ActionType,
    AssertionType,
    PhaseType,
    TestAction,
    TestAssertion,
    TestPhase,
    TestScenario,
)

# RTI XML QoS kind strings
_RELIABILITY_TO_XML = {
    "reliable": "RELIABLE_RELIABILITY_QOS",
    "best_effort": "BEST_EFFORT_RELIABILITY_QOS",
}
_DURABILITY_TO_XML = {
    "volatile": "VOLATILE_DURABILITY_QOS",
    "transient_local": "TRANSIENT_LOCAL_DURABILITY_QOS",
    "transient": "TRANSIENT_DURABILITY_QOS",
    "persistent": "PERSISTENT_DURABILITY_QOS",
}
_HISTORY_TO_XML = {
    "keep_last": "KEEP_LAST_HISTORY_QOS",
    "keep_all": "KEEP_ALL_HISTORY_QOS",
}


def build_from_legacy(config: SimulationConfig) -> tuple[DdsProfile, TestScenario]:
    """Convert a legacy SimulationConfig to a DdsProfile + TestScenario pair."""
    profile = _build_profile(config)
    scenario = _build_scenario(config)
    return profile, scenario


def _build_profile(config: SimulationConfig) -> DdsProfile:
    """Synthesize a DdsProfile from SimulationConfig."""

    # Build type definitions from topic fields
    type_defs = []
    for topic in config.topics:
        if topic.fields:
            members = [
                TypeMember(name=f.name, type=_map_field_type(f.type))
                for f in topic.fields
            ]
            type_defs.append(TypeDef(name=topic.name, kind="struct", members=members))

    # Build QoS profiles
    qos_profiles = []
    topic_qos_map: dict[str, str] = {}  # topic_name -> qos_profile_name
    for topic in config.topics:
        qos_name = f"{topic.name}_qos"
        qos_profiles.append(
            QosProfileDef(
                name=qos_name,
                datawriter_qos=_qos_to_endpoint(topic.qos),
                datareader_qos=_qos_to_endpoint(topic.qos),
            )
        )
        topic_qos_map[topic.name] = qos_name

    qos_lib = QosLibrary(name="LegacyQos", profiles=qos_profiles) if qos_profiles else None

    # Build domain with topics
    registered_types = [
        RegisteredType(name=t.name, type_ref=t.name)
        for t in config.topics
    ]
    topics = [
        TopicDef(
            name=t.name,
            register_type_ref=t.name,
            topic_qos_base_name=f"LegacyQos::{topic_qos_map[t.name]}" if t.name in topic_qos_map else None,
        )
        for t in config.topics
    ]
    domain = DomainDef(
        name="LegacyDomain",
        domain_id=config.domain_id,
        registered_types=registered_types,
        topics=topics,
    )

    # Build participants
    participants = []
    for p in config.participants:
        publishers = []
        subscribers = []

        if p.writers:
            writers = []
            for w in p.writers:
                w_qos = None
                if w.qos_override:
                    w_qos = _qos_to_endpoint(w.qos_override)
                elif w.topic in topic_qos_map:
                    w_qos = EndpointQos(base_name=f"LegacyQos::{topic_qos_map[w.topic]}")
                writers.append(
                    DataWriterDef(name=f"{p.name}_{w.topic}_writer", topic_ref=w.topic, datawriter_qos=w_qos)
                )
            publishers.append(PublisherDef(name=f"{p.name}_pub", data_writers=writers))

        if p.readers:
            readers = []
            for r in p.readers:
                r_qos = None
                if r.qos_override:
                    r_qos = _qos_to_endpoint(r.qos_override)
                elif r.topic in topic_qos_map:
                    r_qos = EndpointQos(base_name=f"LegacyQos::{topic_qos_map[r.topic]}")
                readers.append(
                    DataReaderDef(name=f"{p.name}_{r.topic}_reader", topic_ref=r.topic, datareader_qos=r_qos)
                )
            subscribers.append(SubscriberDef(name=f"{p.name}_sub", data_readers=readers))

        participants.append(
            ParticipantDef(
                name=p.name,
                domain_ref="LegacyDomains::LegacyDomain",
                publishers=publishers,
                subscribers=subscribers,
            )
        )

    return DdsProfile(
        name=config.name,
        qos_libraries=[qos_lib] if qos_lib else [],
        type_definitions=type_defs,
        domain_libraries=[DomainLibrary(name="LegacyDomains", domains=[domain])],
        participant_libraries=[
            DomainParticipantLibrary(name="LegacyParticipants", participants=participants)
        ],
    )


def _build_scenario(config: SimulationConfig) -> TestScenario:
    """Synthesize a TestScenario from SimulationConfig."""

    # Setup phase: start all participants
    setup_actions = [
        TestAction(type=ActionType.START_PARTICIPANT, participant_ref=p.name)
        for p in config.participants
    ]

    # Test phase: send messages for each writer
    test_actions = []
    for p in config.participants:
        for w in p.writers:
            test_actions.append(
                TestAction(
                    type=ActionType.SEND_MESSAGES,
                    participant_ref=p.name,
                    params={
                        "topic": w.topic,
                        "count": w.message_count,
                        "interval_ms": w.send_interval_ms,
                    },
                )
            )

    # Teardown: stop all participants
    teardown_actions = [
        TestAction(type=ActionType.STOP_PARTICIPANT, participant_ref=p.name)
        for p in config.participants
    ]

    phases = [
        TestPhase(name="setup", phase_type=PhaseType.SETUP, actions=setup_actions),
        TestPhase(name="test", phase_type=PhaseType.TEST, actions=test_actions),
        TestPhase(name="teardown", phase_type=PhaseType.TEARDOWN, actions=teardown_actions),
    ]

    # Assertions from config flags
    assertions = [
        TestAssertion(type=AssertionType.DISCOVERY_COMPLETE),
        TestAssertion(type=AssertionType.ALL_MATCHED),
        TestAssertion(type=AssertionType.NO_ERRORS),
    ]

    if not config.allow_message_loss:
        assertions.append(TestAssertion(type=AssertionType.DELIVERY_COMPLETE))
    else:
        assertions.append(
            TestAssertion(
                type=AssertionType.MAX_LOSS_PERCENT,
                params={"threshold": config.max_acceptable_loss_percent},
            )
        )

    return TestScenario(
        name=f"{config.name}_scenario",
        description=f"Auto-generated from legacy config: {config.description}",
        timeout_seconds=config.timeout_seconds,
        phases=phases,
        assertions=assertions,
    )


def _qos_to_endpoint(qos) -> EndpointQos:
    """Convert a Simulata QosProfile to an EndpointQos."""
    return EndpointQos(
        reliability_kind=_RELIABILITY_TO_XML.get(qos.reliability.value),
        durability_kind=_DURABILITY_TO_XML.get(qos.durability.value),
        history_kind=_HISTORY_TO_XML.get(qos.history_kind.value),
        history_depth=qos.history_depth,
    )


def _map_field_type(field_type: str) -> str:
    """Map Simulata field types to RTI-style type names."""
    mapping = {
        "int32": "long",
        "int64": "longLong",
        "float32": "float",
        "float64": "double",
        "string": "string",
        "bool": "boolean",
        "bytes": "sequence<octet>",
    }
    return mapping.get(field_type, field_type)