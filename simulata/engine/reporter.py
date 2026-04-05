"""Event reporter abstraction for controller/runner communication.

Reporters transport simulation events from runners back to the controller.
In-process mode uses direct callback. Distributed mode uses HTTP POST.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable

import httpx

from simulata.events.tracker import EventTracker
from simulata.events.types import SimulationEvent


class EventReporter(ABC):
    """Abstract interface for reporting simulation events."""

    @abstractmethod
    async def report(self, event: SimulationEvent) -> None:
        """Report a single event."""
        ...

    @abstractmethod
    async def report_completion(self, status: str, stats: dict) -> None:
        """Report simulation completion with final stats."""
        ...

    @abstractmethod
    async def close(self) -> None:
        """Cleanup resources."""
        ...


class InProcessReporter(EventReporter):
    """Reports events directly to an in-process EventTracker.

    Used when the runner and controller are in the same process.
    """

    def __init__(self, tracker: EventTracker) -> None:
        self._tracker = tracker

    async def report(self, event: SimulationEvent) -> None:
        self._tracker.record(event)

    async def report_completion(self, status: str, stats: dict) -> None:
        # Stats are already in the tracker
        pass

    async def close(self) -> None:
        pass


class HttpReporter(EventReporter):
    """Reports events to the controller via HTTP POST.

    Used when the runner is a separate process/container.
    Events are POSTed to the controller's /api/events/report endpoint.
    """

    def __init__(
        self,
        controller_url: str,
        run_id: str,
        batch_size: int = 50,
    ) -> None:
        self._base_url = controller_url.rstrip("/")
        self._run_id = run_id
        self._batch_size = batch_size
        self._buffer: list[dict] = []
        self._client = httpx.AsyncClient(timeout=30.0)

    async def report(self, event: SimulationEvent) -> None:
        event_data = {
            "run_id": self._run_id,
            "timestamp": event.timestamp.isoformat(),
            "category": event.category.value,
            "severity": event.severity.value,
            "participant": event.participant,
            "topic": event.topic,
            "endpoint": event.endpoint,
            "message_seq": event.message_seq,
            "message": event.message,
            "detail": event.detail,
        }
        self._buffer.append(event_data)

        if len(self._buffer) >= self._batch_size:
            await self._flush()

    async def _flush(self) -> None:
        if not self._buffer:
            return
        batch = self._buffer[:]
        self._buffer.clear()
        await self._client.post(
            f"{self._base_url}/api/events/report",
            json={"events": batch},
        )

    async def report_completion(self, status: str, stats: dict) -> None:
        await self._flush()
        await self._client.post(
            f"{self._base_url}/api/runs/{self._run_id}/complete",
            json={"status": status, "stats": stats},
        )

    async def close(self) -> None:
        await self._flush()
        await self._client.aclose()
