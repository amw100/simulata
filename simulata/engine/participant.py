"""DDS participant, reader, and writer simulation."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from simulata.config import ParticipantConfig, QosProfile, ReaderConfig, WriterConfig
from simulata.events.tracker import EventTracker
from simulata.events.types import EventCategory, SimulationEvent

from .transport import DdsSample, Transport, TransportListener


class EndpointListener(TransportListener):
    """Bridges transport events to the event tracker."""

    def __init__(self, tracker: EventTracker, participant_name: str) -> None:
        self._tracker = tracker
        self._participant = participant_name

    def on_subscription_matched(
        self, reader_id: str, writer_id: str, topic: str, current_count: int
    ) -> None:
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.SUBSCRIPTION_MATCHED,
                participant=self._participant,
                topic=topic,
                endpoint=reader_id,
                message=f"Reader {reader_id} matched writer {writer_id} "
                f"(total matched: {current_count})",
                detail={"writer_id": writer_id, "current_count": current_count},
            )
        )

    def on_publication_matched(
        self, writer_id: str, reader_id: str, topic: str, current_count: int
    ) -> None:
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.PUBLICATION_MATCHED,
                participant=self._participant,
                topic=topic,
                endpoint=writer_id,
                message=f"Writer {writer_id} matched reader {reader_id} "
                f"(total matched: {current_count})",
                detail={"reader_id": reader_id, "current_count": current_count},
            )
        )

    def on_incompatible_qos(
        self,
        endpoint_id: str,
        topic: str,
        policy_name: str,
        offered: str,
        requested: str,
    ) -> None:
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.INCOMPATIBLE_QOS_OFFERED,
                participant=self._participant,
                topic=topic,
                endpoint=endpoint_id,
                message=f"Incompatible QoS on {endpoint_id} for topic {topic}: "
                f"policy={policy_name} offered={offered} requested={requested}",
                detail={
                    "policy": policy_name,
                    "offered": str(offered),
                    "requested": str(requested),
                },
            )
        )

    def on_data_available(self, reader_id: str, sample: DdsSample) -> None:
        receive_ns = time.time_ns()
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.MESSAGE_RECEIVED,
                participant=self._participant,
                topic=sample.topic,
                endpoint=reader_id,
                message_seq=sample.sequence_number,
                message=f"Reader {reader_id} received seq {sample.sequence_number} "
                f"from {sample.writer_id}",
                detail={
                    "writer_id": sample.writer_id,
                    "send_timestamp_ns": sample.timestamp_ns,
                    "receive_timestamp_ns": receive_ns,
                    "payload": sample.payload,
                },
            )
        )

    def on_sample_lost(
        self, reader_id: str, topic: str, total_count: int, reason: str
    ) -> None:
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.MESSAGE_LOST,
                participant=self._participant,
                topic=topic,
                endpoint=reader_id,
                message=f"Sample lost on {reader_id}: {reason} (total: {total_count})",
                detail={"total_count": total_count, "reason": reason},
            )
        )

    def on_deadline_missed(self, endpoint_id: str, topic: str) -> None:
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.DEADLINE_MISSED,
                participant=self._participant,
                topic=topic,
                endpoint=endpoint_id,
                message=f"Deadline missed on {endpoint_id} for topic {topic}",
            )
        )


class SimulatedWriter:
    """A data writer that publishes samples on a topic."""

    def __init__(
        self,
        writer_id: str,
        config: WriterConfig,
        transport: Transport,
        tracker: EventTracker,
        participant_name: str,
        topic_qos: QosProfile | None = None,
    ) -> None:
        self.writer_id = writer_id
        self.config = config
        self._transport = transport
        self._tracker = tracker
        self._participant = participant_name
        self._seq = 0
        self._listener = EndpointListener(tracker, participant_name)

        qos = config.qos_override or topic_qos or QosProfile()
        transport.create_writer(writer_id, config.topic, qos, self._listener)
        tracker.record(
            SimulationEvent(
                category=EventCategory.WRITER_CREATED,
                participant=participant_name,
                topic=config.topic,
                endpoint=writer_id,
                message=f"Writer {writer_id} created on topic {config.topic}",
            )
        )

    async def publish_all(self, payload_generator=None) -> int:
        """Publish all configured messages. Returns number sent."""
        count = 0
        for i in range(self.config.message_count):
            self._seq += 1
            payload = (
                payload_generator(self._seq)
                if payload_generator
                else {"seq": self._seq, "writer": self.writer_id}
            )

            sample = DdsSample(
                topic=self.config.topic,
                sequence_number=self._seq,
                writer_id=self.writer_id,
                payload=payload,
                timestamp_ns=time.time_ns(),
            )

            self._transport.write(self.writer_id, sample)
            self._tracker.record(
                SimulationEvent(
                    category=EventCategory.MESSAGE_SENT,
                    participant=self._participant,
                    topic=self.config.topic,
                    endpoint=self.writer_id,
                    message_seq=self._seq,
                    message=f"Writer {self.writer_id} sent seq {self._seq}",
                    detail={"payload": payload},
                )
            )
            count += 1

            if self.config.send_interval_ms > 0:
                await asyncio.sleep(self.config.send_interval_ms / 1000.0)

        return count

    def destroy(self) -> None:
        self._transport.destroy_writer(self.writer_id)
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.WRITER_DESTROYED,
                participant=self._participant,
                topic=self.config.topic,
                endpoint=self.writer_id,
                message=f"Writer {self.writer_id} destroyed",
            )
        )


class SimulatedReader:
    """A data reader that subscribes to a topic."""

    def __init__(
        self,
        reader_id: str,
        config: ReaderConfig,
        transport: Transport,
        tracker: EventTracker,
        participant_name: str,
        topic_qos: QosProfile | None = None,
    ) -> None:
        self.reader_id = reader_id
        self.config = config
        self._transport = transport
        self._tracker = tracker
        self._participant = participant_name
        self._listener = EndpointListener(tracker, participant_name)

        qos = config.qos_override or topic_qos or QosProfile()
        transport.create_reader(reader_id, config.topic, qos, self._listener)
        tracker.record(
            SimulationEvent(
                category=EventCategory.READER_CREATED,
                participant=participant_name,
                topic=config.topic,
                endpoint=reader_id,
                message=f"Reader {reader_id} created on topic {config.topic}",
            )
        )

    def destroy(self) -> None:
        self._transport.destroy_reader(self.reader_id)
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.READER_DESTROYED,
                participant=self._participant,
                topic=self.config.topic,
                endpoint=self.reader_id,
                message=f"Reader {self.reader_id} destroyed",
            )
        )


class SimulatedParticipant:
    """A DDS domain participant containing readers and writers."""

    def __init__(
        self,
        config: ParticipantConfig,
        transport: Transport,
        tracker: EventTracker,
        topic_qos_map: dict[str, QosProfile] | None = None,
    ) -> None:
        self.config = config
        self.name = config.name
        self._transport = transport
        self._tracker = tracker
        self._topic_qos_map = topic_qos_map or {}
        self.writers: list[SimulatedWriter] = []
        self.readers: list[SimulatedReader] = []

        tracker.record(
            SimulationEvent(
                category=EventCategory.PARTICIPANT_CREATED,
                participant=self.name,
                message=f"Participant {self.name} created (domain {config.domain_id})",
                detail={"domain_id": config.domain_id},
            )
        )

    def create_endpoints(self) -> None:
        """Create all configured readers and writers."""
        for i, wc in enumerate(self.config.writers):
            writer_id = f"{self.name}/writer/{wc.topic}/{i}"
            topic_qos = self._topic_qos_map.get(wc.topic)
            writer = SimulatedWriter(
                writer_id, wc, self._transport, self._tracker, self.name,
                topic_qos=topic_qos,
            )
            self.writers.append(writer)

        for i, rc in enumerate(self.config.readers):
            reader_id = f"{self.name}/reader/{rc.topic}/{i}"
            topic_qos = self._topic_qos_map.get(rc.topic)
            reader = SimulatedReader(
                reader_id, rc, self._transport, self._tracker, self.name,
                topic_qos=topic_qos,
            )
            self.readers.append(reader)

    async def run_writers(self) -> dict[str, int]:
        """Run all writers concurrently. Returns {writer_id: messages_sent}."""
        tasks = []
        for w in self.writers:
            tasks.append((w.writer_id, asyncio.create_task(w.publish_all())))

        results = {}
        for writer_id, task in tasks:
            results[writer_id] = await task
        return results

    def destroy(self) -> None:
        for w in self.writers:
            w.destroy()
        for r in self.readers:
            r.destroy()
        self._tracker.record(
            SimulationEvent(
                category=EventCategory.PARTICIPANT_DESTROYED,
                participant=self.name,
                message=f"Participant {self.name} destroyed",
            )
        )
