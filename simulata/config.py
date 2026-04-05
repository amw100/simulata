"""Configuration models for simulation definitions."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class ReliabilityKind(str, Enum):
    RELIABLE = "reliable"
    BEST_EFFORT = "best_effort"


class DurabilityKind(str, Enum):
    VOLATILE = "volatile"
    TRANSIENT_LOCAL = "transient_local"
    TRANSIENT = "transient"
    PERSISTENT = "persistent"


class HistoryKind(str, Enum):
    KEEP_LAST = "keep_last"
    KEEP_ALL = "keep_all"


class OwnershipKind(str, Enum):
    SHARED = "shared"
    EXCLUSIVE = "exclusive"


class QosProfile(BaseModel):
    """QoS profile configuration matching DDS QoS policies."""

    name: str = "default"
    reliability: ReliabilityKind = ReliabilityKind.RELIABLE
    durability: DurabilityKind = DurabilityKind.VOLATILE
    history_kind: HistoryKind = HistoryKind.KEEP_LAST
    history_depth: int = 1
    deadline_ms: int | None = None
    lifespan_ms: int | None = None
    ownership: OwnershipKind = OwnershipKind.SHARED
    ownership_strength: int = 0


class TopicField(BaseModel):
    """A single field in a topic's data schema."""

    name: str
    type: str = "string"  # string, int32, int64, float32, float64, bool, bytes
    default: Any = None


class TopicConfig(BaseModel):
    """Configuration for a DDS topic."""

    name: str
    domain_id: int = 0
    fields: list[TopicField] = Field(default_factory=list)
    qos: QosProfile = Field(default_factory=QosProfile)


class WriterConfig(BaseModel):
    """Configuration for a data writer endpoint."""

    topic: str
    qos_override: QosProfile | None = None
    message_count: int = 100
    send_interval_ms: int = 10
    payload_size_bytes: int | None = None


class ReaderConfig(BaseModel):
    """Configuration for a data reader endpoint."""

    topic: str
    qos_override: QosProfile | None = None
    expected_count: int | None = None  # None = infer from writers


class ParticipantConfig(BaseModel):
    """Configuration for a DDS domain participant."""

    name: str
    domain_id: int = 0
    writers: list[WriterConfig] = Field(default_factory=list)
    readers: list[ReaderConfig] = Field(default_factory=list)


class SimulationConfig(BaseModel):
    """Top-level simulation configuration."""

    name: str
    description: str = ""
    domain_id: int = 0
    topics: list[TopicConfig] = Field(default_factory=list)
    participants: list[ParticipantConfig] = Field(default_factory=list)
    timeout_seconds: float = 30.0
    allow_message_loss: bool = False
    max_acceptable_loss_percent: float = 0.0

    @classmethod
    def from_yaml(cls, path: str | Path) -> SimulationConfig:
        with open(path) as f:
            data = yaml.safe_load(f)
        return cls(**data)

    def to_yaml(self, path: str | Path) -> None:
        with open(path, "w") as f:
            yaml.dump(
                self.model_dump(mode="json"),
                f,
                default_flow_style=False,
                sort_keys=False,
            )
