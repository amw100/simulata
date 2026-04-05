"""DDS transport abstraction layer.

Provides a pluggable transport so simulations can run with either:
- The built-in simulated transport (no RTI license needed)
- Real RTI Connext DDS (when rti.connextdds is available)
"""

from __future__ import annotations

import asyncio
import random
import threading
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from simulata.config import DurabilityKind, HistoryKind, QosProfile, ReliabilityKind

# Durability kinds that guarantee history replay to late-joining readers
_DURABLE_KINDS = {DurabilityKind.TRANSIENT_LOCAL, DurabilityKind.TRANSIENT, DurabilityKind.PERSISTENT}


@dataclass
class DdsSample:
    """A single DDS data sample."""

    topic: str
    sequence_number: int
    writer_id: str
    payload: dict[str, Any]
    timestamp_ns: int = 0


class TransportListener(ABC):
    """Callbacks for DDS transport events."""

    def on_subscription_matched(
        self, reader_id: str, writer_id: str, topic: str, current_count: int
    ) -> None:
        pass

    def on_publication_matched(
        self, writer_id: str, reader_id: str, topic: str, current_count: int
    ) -> None:
        pass

    def on_incompatible_qos(
        self,
        endpoint_id: str,
        topic: str,
        policy_name: str,
        offered: str,
        requested: str,
    ) -> None:
        pass

    def on_data_available(self, reader_id: str, sample: DdsSample) -> None:
        pass

    def on_sample_lost(
        self, reader_id: str, topic: str, total_count: int, reason: str
    ) -> None:
        pass

    def on_deadline_missed(self, endpoint_id: str, topic: str) -> None:
        pass


class Transport(ABC):
    """Abstract DDS transport interface."""

    @abstractmethod
    def create_writer(
        self, writer_id: str, topic: str, qos: QosProfile, listener: TransportListener
    ) -> None:
        ...

    @abstractmethod
    def create_reader(
        self, reader_id: str, topic: str, qos: QosProfile, listener: TransportListener
    ) -> None:
        ...

    @abstractmethod
    def write(self, writer_id: str, sample: DdsSample) -> None:
        ...

    @abstractmethod
    def destroy_writer(self, writer_id: str) -> None:
        ...

    @abstractmethod
    def destroy_reader(self, reader_id: str) -> None:
        ...

    @abstractmethod
    def shutdown(self) -> None:
        ...


@dataclass
class _TopicState:
    """Internal state for a topic in the simulated transport."""

    writers: dict[str, QosProfile] = field(default_factory=dict)
    readers: dict[str, QosProfile] = field(default_factory=dict)
    writer_listeners: dict[str, TransportListener] = field(default_factory=dict)
    reader_listeners: dict[str, TransportListener] = field(default_factory=dict)


class SimulatedTransport(Transport):
    """In-process DDS transport that simulates RTPS discovery and data exchange.

    Performs QoS compatibility checks and delivers samples to matched readers.
    Simulates subscription/publication matched events on endpoint creation.

    When ``latency_ms > 0`` messages are queued and delivered asynchronously
    with a configurable delay, simulating realistic network behaviour.
    """

    def __init__(
        self,
        latency_ms: float = 0,
        latency_jitter_ms: float = 0,
    ) -> None:
        self._topics: dict[str, _TopicState] = defaultdict(_TopicState)
        self._lock = threading.Lock()
        self._latency_ms = latency_ms
        self._latency_jitter_ms = latency_jitter_ms
        # Async delivery state (only used when latency_ms > 0)
        self._delivery_queues: dict[str, asyncio.Queue] = {}  # reader_id -> queue
        self._delivery_tasks: dict[str, asyncio.Task] = {}
        self._shutting_down = False
        # Durability: per-writer sample cache for TRANSIENT_LOCAL replay
        self._writer_sample_cache: dict[str, list[DdsSample]] = {}
        # Deadline tracking: last write time (ns) per writer
        self._writer_last_write_ns: dict[str, int] = {}
        # Direct lookups for deadline_missed notifications
        self._writer_listener_map: dict[str, TransportListener] = {}
        self._writer_topic_map: dict[str, str] = {}

    def _check_qos_compatible(
        self, writer_qos: QosProfile, reader_qos: QosProfile
    ) -> tuple[bool, str]:
        """Check if writer and reader QoS are compatible per DDS spec.

        Implements the OFFERED_INCOMPATIBLE_QOS rules from OMG DDS spec §2.2.3.
        """
        # Reliability: writer BEST_EFFORT is incompatible with reader RELIABLE
        if (
            writer_qos.reliability == ReliabilityKind.BEST_EFFORT
            and reader_qos.reliability == ReliabilityKind.RELIABLE
        ):
            return False, "reliability"

        # Durability: writer durability must be >= reader durability
        durability_order = ["volatile", "transient_local", "transient", "persistent"]
        w_dur = durability_order.index(writer_qos.durability.value)
        r_dur = durability_order.index(reader_qos.durability.value)
        if w_dur < r_dur:
            return False, "durability"

        # Ownership: kind must match exactly (SHARED vs EXCLUSIVE)
        if writer_qos.ownership != reader_qos.ownership:
            return False, "ownership"

        # Deadline: writer must commit to publishing at least as often as reader requests.
        # writer.deadline_ms <= reader.deadline_ms (smaller period = higher frequency).
        # If reader requires a deadline but writer offers none (infinite period), incompatible.
        if reader_qos.deadline_ms is not None:
            if writer_qos.deadline_ms is None or writer_qos.deadline_ms > reader_qos.deadline_ms:
                return False, "deadline"

        return True, ""

    def _perform_matching(self, topic: str) -> None:
        """Run discovery matching for all endpoints on a topic."""
        state = self._topics[topic]

        for writer_id, writer_qos in state.writers.items():
            w_listener = state.writer_listeners.get(writer_id)
            matched_count = 0

            for reader_id, reader_qos in state.readers.items():
                r_listener = state.reader_listeners.get(reader_id)
                compatible, policy = self._check_qos_compatible(
                    writer_qos, reader_qos
                )

                if compatible:
                    matched_count += 1
                    if r_listener:
                        r_listener.on_subscription_matched(
                            reader_id, writer_id, topic, matched_count
                        )
                    if w_listener:
                        w_listener.on_publication_matched(
                            writer_id, reader_id, topic, matched_count
                        )
                else:
                    if w_listener:
                        w_listener.on_incompatible_qos(
                            writer_id,
                            topic,
                            policy,
                            getattr(writer_qos, policy, "unknown")
                            if hasattr(writer_qos, policy)
                            else "unknown",
                            getattr(reader_qos, policy, "unknown")
                            if hasattr(reader_qos, policy)
                            else "unknown",
                        )
                    if r_listener:
                        r_listener.on_incompatible_qos(
                            reader_id,
                            topic,
                            policy,
                            getattr(writer_qos, policy, "unknown")
                            if hasattr(writer_qos, policy)
                            else "unknown",
                            getattr(reader_qos, policy, "unknown")
                            if hasattr(reader_qos, policy)
                            else "unknown",
                        )

    def create_writer(
        self, writer_id: str, topic: str, qos: QosProfile, listener: TransportListener
    ) -> None:
        with self._lock:
            state = self._topics[topic]
            state.writers[writer_id] = qos
            state.writer_listeners[writer_id] = listener
            # Initialize per-writer tracking
            self._writer_last_write_ns[writer_id] = 0
            self._writer_listener_map[writer_id] = listener
            self._writer_topic_map[writer_id] = topic
            if qos.durability in _DURABLE_KINDS:
                self._writer_sample_cache.setdefault(writer_id, [])
            self._perform_matching(topic)

    def create_reader(
        self, reader_id: str, topic: str, qos: QosProfile, listener: TransportListener
    ) -> None:
        with self._lock:
            state = self._topics[topic]
            state.readers[reader_id] = qos
            state.reader_listeners[reader_id] = listener

            # Start async delivery loop BEFORE matching so it's ready for any delivery
            if self._latency_ms > 0 and reader_id not in self._delivery_queues:
                q: asyncio.Queue = asyncio.Queue()
                self._delivery_queues[reader_id] = q
                try:
                    loop = asyncio.get_running_loop()
                    self._delivery_tasks[reader_id] = loop.create_task(
                        self._delivery_loop(reader_id, q, listener)
                    )
                except RuntimeError:
                    pass  # No running loop — sync context, tests

            self._perform_matching(topic)

            # TRANSIENT_LOCAL replay: if reader has durable QoS, replay cached samples
            # from all compatible durable writers (simulates historical data delivery).
            if qos.durability in _DURABLE_KINDS:
                for writer_id, writer_qos in state.writers.items():
                    if writer_qos.durability not in _DURABLE_KINDS:
                        continue
                    compatible, _ = self._check_qos_compatible(writer_qos, qos)
                    if not compatible:
                        continue
                    for sample in self._writer_sample_cache.get(writer_id, []):
                        if self._latency_ms > 0:
                            q = self._delivery_queues.get(reader_id)
                            if q:
                                q.put_nowait((reader_id, sample))
                        else:
                            listener.on_data_available(reader_id, sample)

    def write(self, writer_id: str, sample: DdsSample) -> None:
        with self._lock:
            topic = sample.topic
            state = self._topics.get(topic)
            if not state:
                return

            writer_qos = state.writers.get(writer_id)
            if not writer_qos:
                return

            # Track last write time for deadline checking
            self._writer_last_write_ns[writer_id] = sample.timestamp_ns or time.time_ns()

            # Cache sample for TRANSIENT_LOCAL durability replay to late joiners
            if writer_qos.durability in _DURABLE_KINDS:
                cache = self._writer_sample_cache.setdefault(writer_id, [])
                cache.append(sample)
                # Bound by history_depth when KEEP_LAST
                if writer_qos.history_kind != HistoryKind.KEEP_ALL:
                    depth = writer_qos.history_depth
                    if len(cache) > depth:
                        self._writer_sample_cache[writer_id] = cache[-depth:]

            # Deliver to all compatible readers
            for reader_id, reader_qos in state.readers.items():
                compatible, _ = self._check_qos_compatible(writer_qos, reader_qos)
                if compatible:
                    listener = state.reader_listeners.get(reader_id)
                    if listener:
                        if self._latency_ms > 0:
                            q = self._delivery_queues.get(reader_id)
                            if q:
                                q.put_nowait((reader_id, sample))
                        else:
                            listener.on_data_available(reader_id, sample)

    def destroy_writer(self, writer_id: str) -> None:
        with self._lock:
            for topic, state in self._topics.items():
                if writer_id in state.writers:
                    del state.writers[writer_id]
                    state.writer_listeners.pop(writer_id, None)
                    break
            self._writer_sample_cache.pop(writer_id, None)
            self._writer_last_write_ns.pop(writer_id, None)
            self._writer_listener_map.pop(writer_id, None)
            self._writer_topic_map.pop(writer_id, None)

    def destroy_reader(self, reader_id: str) -> None:
        with self._lock:
            for topic, state in self._topics.items():
                if reader_id in state.readers:
                    del state.readers[reader_id]
                    state.reader_listeners.pop(reader_id, None)
                    break
            # Cancel delivery task
            task = self._delivery_tasks.pop(reader_id, None)
            if task:
                task.cancel()
            self._delivery_queues.pop(reader_id, None)

    async def _delivery_loop(
        self, reader_id: str, q: asyncio.Queue, listener: TransportListener
    ) -> None:
        """Async delivery loop — drains queue with simulated latency."""
        try:
            while not self._shutting_down:
                reader_id_msg, sample = await q.get()
                delay = self._latency_ms / 1000.0
                if self._latency_jitter_ms > 0:
                    delay += random.uniform(0, self._latency_jitter_ms / 1000.0)
                await asyncio.sleep(delay)
                listener.on_data_available(reader_id_msg, sample)
        except asyncio.CancelledError:
            # Drain remaining items before exiting
            while not q.empty():
                reader_id_msg, sample = q.get_nowait()
                listener.on_data_available(reader_id_msg, sample)

    def check_deadlines(self) -> None:
        """Fire deadline_missed events for writers that have not written within their deadline.

        Should be called after all scenario phases complete but before transport shutdown,
        so that deadline violations are captured in the event tracker before assertions run.
        """
        now_ns = time.time_ns()
        with self._lock:
            for writer_id, last_ns in list(self._writer_last_write_ns.items()):
                topic = self._writer_topic_map.get(writer_id)
                if not topic:
                    continue
                state = self._topics.get(topic)
                if not state:
                    continue
                writer_qos = state.writers.get(writer_id)
                if writer_qos is None or writer_qos.deadline_ms is None:
                    continue
                # Only check writers that have published at least once
                if last_ns == 0:
                    continue
                elapsed_ms = (now_ns - last_ns) / 1_000_000
                if elapsed_ms > writer_qos.deadline_ms:
                    listener = self._writer_listener_map.get(writer_id)
                    if listener:
                        listener.on_deadline_missed(writer_id, topic)

    async def drain(self) -> None:
        """Wait for all async delivery queues to drain."""
        if self._latency_ms <= 0:
            return
        for q in self._delivery_queues.values():
            while not q.empty():
                await asyncio.sleep(0.01)
        # Give final deliveries time to complete
        await asyncio.sleep(self._latency_ms / 1000.0 + 0.05)

    def shutdown(self) -> None:
        self._shutting_down = True
        for task in self._delivery_tasks.values():
            task.cancel()
        self._delivery_tasks.clear()
        self._delivery_queues.clear()
        with self._lock:
            self._topics.clear()
