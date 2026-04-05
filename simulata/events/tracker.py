"""Event tracking and aggregation for simulation runs."""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field

from .types import EventCategory, EventSeverity, SimulationEvent


@dataclass
class MessageStats:
    """Tracks message send/receive counts per topic."""

    sent: int = 0
    received: int = 0
    lost: int = 0
    rejected: int = 0

    @property
    def loss_percent(self) -> float:
        if self.sent == 0:
            return 0.0
        return (self.lost / self.sent) * 100.0

    @property
    def receive_percent(self) -> float:
        if self.sent == 0:
            return 0.0
        return (self.received / self.sent) * 100.0


@dataclass
class EventTracker:
    """Thread-safe event collection and aggregation."""

    max_events: int = 50_000
    events: deque[SimulationEvent] = field(default=None)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _topic_stats: dict[str, MessageStats] = field(
        default_factory=lambda: defaultdict(MessageStats)
    )
    _callbacks: list = field(default_factory=list)
    _total_recorded: int = field(default=0)

    def __post_init__(self) -> None:
        if self.events is None:
            self.events = deque(maxlen=self.max_events)

    def on_event(self, callback) -> None:
        """Register a callback to be invoked for each event."""
        self._callbacks.append(callback)

    def record(self, event: SimulationEvent) -> None:
        """Record an event, update stats, and notify callbacks."""
        with self._lock:
            self.events.append(event)
            self._total_recorded += 1
            self._update_stats(event)

        for cb in self._callbacks:
            cb(event)

    def _update_stats(self, event: SimulationEvent) -> None:
        topic = event.topic or "__global__"
        stats = self._topic_stats[topic]

        if event.category == EventCategory.MESSAGE_SENT:
            stats.sent += 1
        elif event.category == EventCategory.MESSAGE_RECEIVED:
            stats.received += 1
        elif event.category == EventCategory.MESSAGE_LOST:
            stats.lost += 1
        elif event.category == EventCategory.MESSAGE_REJECTED:
            stats.rejected += 1

    def get_topic_stats(self, topic: str) -> MessageStats:
        with self._lock:
            return self._topic_stats.get(topic, MessageStats())

    def get_all_topic_stats(self) -> dict[str, MessageStats]:
        with self._lock:
            return dict(self._topic_stats)

    def get_all_events(self) -> list[SimulationEvent]:
        """Return a copy of all recorded events."""
        with self._lock:
            return list(self.events)

    def get_events_by_category(self, category: EventCategory) -> list[SimulationEvent]:
        with self._lock:
            return [e for e in self.events if e.category == category]

    def get_events_by_severity(
        self, min_severity: EventSeverity
    ) -> list[SimulationEvent]:
        severity_order = [
            EventSeverity.DEBUG,
            EventSeverity.INFO,
            EventSeverity.WARNING,
            EventSeverity.ERROR,
            EventSeverity.CRITICAL,
        ]
        min_idx = severity_order.index(min_severity)
        with self._lock:
            return [
                e
                for e in self.events
                if severity_order.index(e.severity) >= min_idx
            ]

    def get_errors(self) -> list[SimulationEvent]:
        return self.get_events_by_severity(EventSeverity.ERROR)

    def get_incompatible_qos_events(self) -> list[SimulationEvent]:
        with self._lock:
            return [
                e
                for e in self.events
                if e.category
                in (
                    EventCategory.INCOMPATIBLE_QOS_OFFERED,
                    EventCategory.INCOMPATIBLE_QOS_REQUESTED,
                )
            ]

    def get_subscription_matched_events(self) -> list[SimulationEvent]:
        with self._lock:
            return [
                e
                for e in self.events
                if e.category
                in (
                    EventCategory.SUBSCRIPTION_MATCHED,
                    EventCategory.PUBLICATION_MATCHED,
                )
            ]

    @property
    def total_events(self) -> int:
        with self._lock:
            return self._total_recorded

    @property
    def error_count(self) -> int:
        return len(self.get_errors())

    def summary(self) -> dict:
        """Generate a summary of the tracked events."""
        with self._lock:
            category_counts = defaultdict(int)
            severity_counts = defaultdict(int)
            for e in self.events:
                category_counts[e.category.value] += 1
                severity_counts[e.severity.value] += 1

            topic_stats = {}
            for topic, stats in self._topic_stats.items():
                if topic == "__global__":
                    continue
                topic_stats[topic] = {
                    "sent": stats.sent,
                    "received": stats.received,
                    "lost": stats.lost,
                    "rejected": stats.rejected,
                    "loss_percent": round(stats.loss_percent, 2),
                }

            return {
                "total_events": self._total_recorded,
                "by_category": dict(category_counts),
                "by_severity": dict(severity_counts),
                "topic_stats": topic_stats,
            }
