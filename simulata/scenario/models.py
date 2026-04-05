"""Pydantic models for test scenario definition.

These models are JSON-serializable for UI CRUD operations.
Users create scenarios through the web UI; the backend stores them as JSONB.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


# ── Action types ────────────────────────────────────────────────────────────


class ActionType(str, Enum):
    START_PARTICIPANT = "start_participant"
    STOP_PARTICIPANT = "stop_participant"
    SEND_MESSAGES = "send_messages"
    WAIT = "wait"
    VERIFY = "verify"


class TestAction(BaseModel):
    """A single action within a test phase."""

    type: ActionType
    participant_ref: str | None = None  # qualified name from XML participant
    params: dict = Field(default_factory=dict)
    # send_messages params: { topic, count, interval_ms, payload_size_bytes }
    # wait params: { seconds }
    # verify params: { assertion_type, scope, ... }


# ── Phase types ─────────────────────────────────────────────────────────────


class PhaseType(str, Enum):
    SETUP = "setup"
    WARMUP = "warmup"
    TEST = "test"
    TEARDOWN = "teardown"
    CUSTOM = "custom"


class TestPhase(BaseModel):
    """A named phase containing ordered actions."""

    name: str
    phase_type: PhaseType = PhaseType.CUSTOM
    duration_seconds: float | None = None  # max duration, None = until actions complete
    actions: list[TestAction] = Field(default_factory=list)


# ── Assertion types ─────────────────────────────────────────────────────────


class AssertionType(str, Enum):
    DISCOVERY_COMPLETE = "discovery_complete"
    ALL_MATCHED = "all_matched"
    NO_INCOMPATIBLE_QOS = "no_incompatible_qos"
    DELIVERY_COMPLETE = "delivery_complete"
    MAX_LOSS_PERCENT = "max_loss_percent"
    MAX_LATENCY_MS = "max_latency_ms"
    MIN_THROUGHPUT = "min_throughput"
    LATE_JOIN_RECEIVED = "late_join_received"
    ORDERED_DELIVERY = "ordered_delivery"
    PAYLOAD_INTEGRITY = "payload_integrity"
    DOMAIN_ISOLATED = "domain_isolated"
    DEADLINE_NOT_MISSED = "deadline_not_missed"
    NO_ERRORS = "no_errors"


class TestAssertion(BaseModel):
    """A pass/fail criterion for the test run."""

    type: AssertionType
    scope: str = "all"  # "all", specific topic name, or participant name
    params: dict = Field(default_factory=dict)
    # max_loss_percent params: { threshold: 0.0 }
    # max_latency_ms params: { threshold: 100 }
    # min_throughput params: { msgs_per_second: 1000 }
    # late_join_received params: { min_count: 5 }
    # discovery_complete params: { timeout_seconds: 5.0 }


# ── Deploy target ───────────────────────────────────────────────────────────


class DeployMethod(str, Enum):
    LOCAL = "local"
    DOCKER = "docker"
    SSH = "ssh"
    K8S = "k8s"


class DeployTargetConfig(BaseModel):
    """Where to deploy a specific participant."""

    participant_ref: str
    method: DeployMethod = DeployMethod.LOCAL
    host: str | None = None
    image: str | None = None  # for Docker/k8s
    credentials_ref: str | None = None


# ── Top-level scenario ──────────────────────────────────────────────────────


class TestScenario(BaseModel):
    """Complete test scenario definition.

    Created via the CRUD UI and stored as JSONB in the database.
    """

    name: str
    description: str = ""
    dds_profile_id: str | None = None  # FK to dds_profiles table
    timeout_seconds: float = 30.0
    transport_latency_ms: float = 0.0
    transport_jitter_ms: float = 0.0
    phases: list[TestPhase] = Field(default_factory=list)
    assertions: list[TestAssertion] = Field(default_factory=list)
    deploy_targets: list[DeployTargetConfig] = Field(default_factory=list)


# ── Assertion result ────────────────────────────────────────────────────────


class AssertionResult(BaseModel):
    """Result of evaluating a single assertion."""

    passed: bool
    assertion_type: str
    scope: str
    message: str
    details: dict = Field(default_factory=dict)


# ── Run report ──────────────────────────────────────────────────────────────


class RunReport(BaseModel):
    """Structured report generated at run completion."""

    status: str  # "passed" | "failed" | "error"
    duration_seconds: float = 0.0
    assertion_results: list[AssertionResult] = Field(default_factory=list)
    deployment_health: dict = Field(default_factory=dict)
    # { participant_name: { "initialized": true, "discovery_time_ms": 120 } }
    discovery_results: dict = Field(default_factory=dict)
    # { "matches_found": 4, "matches_expected": 4, "incompatible": 0 }
    topic_stats: dict = Field(default_factory=dict)
    # { topic_name: { "sent": 100, "received": 100, "lost": 0, "loss_percent": 0.0 } }
    qos_events: dict = Field(default_factory=dict)
    # { "matched": [...], "incompatible": [...] }
    errors: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "passed"

    @property
    def assertion_pass_count(self) -> int:
        return sum(1 for r in self.assertion_results if r.passed)

    @property
    def assertion_fail_count(self) -> int:
        return sum(1 for r in self.assertion_results if not r.passed)