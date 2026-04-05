"""DDS event type definitions."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EventSeverity(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class EventCategory(str, Enum):
    # DDS lifecycle events
    PARTICIPANT_CREATED = "participant_created"
    PARTICIPANT_DESTROYED = "participant_destroyed"
    WRITER_CREATED = "writer_created"
    WRITER_DESTROYED = "writer_destroyed"
    READER_CREATED = "reader_created"
    READER_DESTROYED = "reader_destroyed"

    # DDS discovery/matching events
    SUBSCRIPTION_MATCHED = "subscription_matched"
    SUBSCRIPTION_UNMATCHED = "subscription_unmatched"
    PUBLICATION_MATCHED = "publication_matched"
    PUBLICATION_UNMATCHED = "publication_unmatched"

    # DDS QoS events
    INCOMPATIBLE_QOS_OFFERED = "incompatible_qos_offered"
    INCOMPATIBLE_QOS_REQUESTED = "incompatible_qos_requested"

    # Data flow events
    MESSAGE_SENT = "message_sent"
    MESSAGE_RECEIVED = "message_received"
    MESSAGE_LOST = "message_lost"
    MESSAGE_REJECTED = "message_rejected"

    # DDS status events
    LIVELINESS_CHANGED = "liveliness_changed"
    DEADLINE_MISSED = "deadline_missed"
    SAMPLE_LOST = "sample_lost"

    # System events
    SIMULATION_STARTED = "simulation_started"
    SIMULATION_COMPLETED = "simulation_completed"
    SIMULATION_FAILED = "simulation_failed"
    ERROR = "error"


# Map categories to default severities
_CATEGORY_SEVERITY: dict[EventCategory, EventSeverity] = {
    EventCategory.PARTICIPANT_CREATED: EventSeverity.INFO,
    EventCategory.PARTICIPANT_DESTROYED: EventSeverity.INFO,
    EventCategory.WRITER_CREATED: EventSeverity.INFO,
    EventCategory.WRITER_DESTROYED: EventSeverity.INFO,
    EventCategory.READER_CREATED: EventSeverity.INFO,
    EventCategory.READER_DESTROYED: EventSeverity.INFO,
    EventCategory.SUBSCRIPTION_MATCHED: EventSeverity.INFO,
    EventCategory.SUBSCRIPTION_UNMATCHED: EventSeverity.WARNING,
    EventCategory.PUBLICATION_MATCHED: EventSeverity.INFO,
    EventCategory.PUBLICATION_UNMATCHED: EventSeverity.WARNING,
    EventCategory.INCOMPATIBLE_QOS_OFFERED: EventSeverity.ERROR,
    EventCategory.INCOMPATIBLE_QOS_REQUESTED: EventSeverity.ERROR,
    EventCategory.MESSAGE_SENT: EventSeverity.DEBUG,
    EventCategory.MESSAGE_RECEIVED: EventSeverity.DEBUG,
    EventCategory.MESSAGE_LOST: EventSeverity.ERROR,
    EventCategory.MESSAGE_REJECTED: EventSeverity.WARNING,
    EventCategory.LIVELINESS_CHANGED: EventSeverity.WARNING,
    EventCategory.DEADLINE_MISSED: EventSeverity.ERROR,
    EventCategory.SAMPLE_LOST: EventSeverity.ERROR,
    EventCategory.SIMULATION_STARTED: EventSeverity.INFO,
    EventCategory.SIMULATION_COMPLETED: EventSeverity.INFO,
    EventCategory.SIMULATION_FAILED: EventSeverity.CRITICAL,
    EventCategory.ERROR: EventSeverity.ERROR,
}


class SimulationEvent(BaseModel):
    """A single event captured during simulation execution."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    category: EventCategory
    severity: EventSeverity | None = None
    participant: str | None = None
    topic: str | None = None
    endpoint: str | None = None  # reader or writer identifier
    message_seq: int | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    message: str = ""

    def model_post_init(self, __context: Any) -> None:
        if self.severity is None:
            self.severity = _CATEGORY_SEVERITY.get(self.category, EventSeverity.INFO)
