"""Auto-generate TestScenario from a DdsProfile using predefined templates.

Templates inspect the profile's topology (participants, writers, readers, topics)
and populate phases/actions/assertions so the user can review and tweak before saving.
"""

from __future__ import annotations

from simulata.dds_profile.models import DdsProfile

from .models import (
    ActionType,
    AssertionType,
    PhaseType,
    TestAction,
    TestAssertion,
    TestPhase,
    TestScenario,
)

# ── Template registry ────────────────────────────────────────────────────────

TEMPLATES: dict[str, dict] = {
    "basic_connectivity": {
        "description": "Start all participants, send 10 messages per writer, verify delivery.",
    },
    "stress_test": {
        "description": "Start all participants, send 1000 messages per writer with latency threshold.",
    },
    "discovery_only": {
        "description": "Start all participants and verify discovery without sending messages.",
    },
    "qos_validation": {
        "description": "Verify QoS matching, delivery, and late-join behavior across all endpoints.",
    },
}


def list_templates() -> list[dict]:
    """Return available template metadata."""
    return [
        {"name": name, "description": meta["description"]}
        for name, meta in TEMPLATES.items()
    ]


def generate_scenario(
    profile: DdsProfile,
    template: str,
    name: str | None = None,
) -> TestScenario:
    """Generate a TestScenario from a DdsProfile using the named template."""
    if template not in TEMPLATES:
        raise ValueError(f"Unknown template: {template}. Available: {list(TEMPLATES)}")

    generators = {
        "basic_connectivity": _basic_connectivity,
        "stress_test": _stress_test,
        "discovery_only": _discovery_only,
        "qos_validation": _qos_validation,
    }

    scenario = generators[template](profile)
    if name:
        scenario.name = name
    return scenario


# ── Helpers ──────────────────────────────────────────────────────────────────


def _start_all_actions(profile: DdsProfile) -> list[TestAction]:
    return [
        TestAction(type=ActionType.START_PARTICIPANT, participant_ref=p.name)
        for p in profile.all_participants
    ]


def _stop_all_actions(profile: DdsProfile) -> list[TestAction]:
    return [
        TestAction(type=ActionType.STOP_PARTICIPANT, participant_ref=p.name)
        for p in profile.all_participants
    ]


def _send_all_actions(profile: DdsProfile, count: int = 10, interval_ms: int = 0) -> list[TestAction]:
    """Create send_messages actions for every writer in the profile."""
    actions: list[TestAction] = []
    for p in profile.all_participants:
        for pub in p.publishers:
            for w in pub.data_writers:
                actions.append(
                    TestAction(
                        type=ActionType.SEND_MESSAGES,
                        participant_ref=p.name,
                        params={
                            "topic": w.topic_ref,
                            "count": count,
                            "interval_ms": interval_ms,
                        },
                    )
                )
    return actions


def _standard_phases(
    profile: DdsProfile,
    test_actions: list[TestAction],
) -> list[TestPhase]:
    return [
        TestPhase(
            name="Setup",
            phase_type=PhaseType.SETUP,
            actions=_start_all_actions(profile),
        ),
        TestPhase(
            name="Test",
            phase_type=PhaseType.TEST,
            actions=test_actions,
        ),
        TestPhase(
            name="Teardown",
            phase_type=PhaseType.TEARDOWN,
            actions=_stop_all_actions(profile),
        ),
    ]


# ── Template generators ─────────────────────────────────────────────────────


def _basic_connectivity(profile: DdsProfile) -> TestScenario:
    test_actions = _send_all_actions(profile, count=10)

    return TestScenario(
        name=f"{profile.name}_basic_connectivity",
        description="Basic connectivity test — verify all endpoints discover each other and messages are delivered.",
        timeout_seconds=30.0,
        phases=_standard_phases(profile, test_actions),
        assertions=[
            TestAssertion(type=AssertionType.DISCOVERY_COMPLETE),
            TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            TestAssertion(type=AssertionType.ALL_MATCHED),
            TestAssertion(type=AssertionType.NO_ERRORS),
        ],
    )


def _stress_test(profile: DdsProfile) -> TestScenario:
    test_actions = _send_all_actions(profile, count=1000, interval_ms=1)

    return TestScenario(
        name=f"{profile.name}_stress_test",
        description="Stress test — high message volume with latency and loss thresholds.",
        timeout_seconds=120.0,
        transport_latency_ms=5.0,
        transport_jitter_ms=2.0,
        phases=_standard_phases(profile, test_actions),
        assertions=[
            TestAssertion(type=AssertionType.DISCOVERY_COMPLETE),
            TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            TestAssertion(type=AssertionType.ALL_MATCHED),
            TestAssertion(
                type=AssertionType.MAX_LATENCY_MS,
                params={"threshold": 100},
            ),
            TestAssertion(
                type=AssertionType.MAX_LOSS_PERCENT,
                params={"threshold": 1.0},
            ),
            TestAssertion(type=AssertionType.NO_ERRORS),
        ],
    )


def _discovery_only(profile: DdsProfile) -> TestScenario:
    test_actions = [
        TestAction(type=ActionType.WAIT, params={"seconds": 5.0}),
    ]

    return TestScenario(
        name=f"{profile.name}_discovery_only",
        description="Discovery-only test — start all participants and verify QoS matching without sending messages.",
        timeout_seconds=30.0,
        phases=_standard_phases(profile, test_actions),
        assertions=[
            TestAssertion(type=AssertionType.DISCOVERY_COMPLETE),
            TestAssertion(type=AssertionType.NO_INCOMPATIBLE_QOS),
            TestAssertion(type=AssertionType.ALL_MATCHED),
            TestAssertion(type=AssertionType.NO_ERRORS),
        ],
    )


def _qos_validation(profile: DdsProfile) -> TestScenario:
    test_actions = _send_all_actions(profile, count=10)

    return TestScenario(
        name=f"{profile.name}_qos_validation",
        description="QoS validation — verify matching, delivery, and late-join behavior.",
        timeout_seconds=30.0,
        phases=_standard_phases(profile, test_actions),
        assertions=[
            TestAssertion(type=AssertionType.DISCOVERY_COMPLETE),
            TestAssertion(type=AssertionType.ALL_MATCHED),
            TestAssertion(type=AssertionType.NO_INCOMPATIBLE_QOS),
            TestAssertion(type=AssertionType.DELIVERY_COMPLETE),
            TestAssertion(type=AssertionType.LATE_JOIN_RECEIVED),
            TestAssertion(type=AssertionType.NO_ERRORS),
        ],
    )
