"""Standalone runner entry point for containerized participant execution.

Usage:
    simulata-runner --controller-url http://controller:8000 --run-id <uuid> --config '{"name": "pub", ...}'

Or via environment variables:
    SIMULATA_CONTROLLER_URL=http://controller:8000
    SIMULATA_RUN_ID=<uuid>
    SIMULATA_PARTICIPANT_CONFIG=<json>
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import click

from simulata.config import ParticipantConfig, QosProfile, SimulationConfig
from simulata.engine.participant import SimulatedParticipant
from simulata.engine.reporter import HttpReporter, InProcessReporter
from simulata.engine.transport import SimulatedTransport
from simulata.events.tracker import EventTracker
from simulata.events.types import EventCategory, SimulationEvent


async def run_participant(
    participant_config: dict,
    topic_qos_map: dict[str, dict],
    controller_url: str | None = None,
    run_id: str | None = None,
) -> None:
    """Execute a single participant and report events."""
    pc = ParticipantConfig(**participant_config)
    qos_map = {name: QosProfile(**qos) for name, qos in topic_qos_map.items()}

    transport = SimulatedTransport()
    tracker = EventTracker()

    # Choose reporter based on whether we're distributed or in-process
    if controller_url and run_id:
        reporter = HttpReporter(controller_url, run_id)
        tracker.on_event(lambda e: asyncio.create_task(reporter.report(e)))
    else:
        reporter = InProcessReporter(tracker)

    participant = SimulatedParticipant(pc, transport, tracker, topic_qos_map=qos_map)
    participant.create_endpoints()

    try:
        if participant.writers:
            await participant.run_writers()

        # For readers without writers in the same process, wait briefly
        # for any incoming messages (in distributed mode, messages come
        # via real DDS transport, not the simulated one)
        if participant.readers and not participant.writers:
            await asyncio.sleep(1.0)

        status = "completed"
        stats = tracker.summary()
    except Exception as e:
        status = "error"
        stats = {"error": str(e)}
    finally:
        participant.destroy()
        transport.shutdown()
        await reporter.report_completion(status, stats)
        await reporter.close()


@click.command("simulata-runner")
@click.option(
    "--controller-url",
    envvar="SIMULATA_CONTROLLER_URL",
    default=None,
    help="Controller API URL for event reporting.",
)
@click.option(
    "--run-id",
    envvar="SIMULATA_RUN_ID",
    default=None,
    help="Run ID assigned by the controller.",
)
@click.option(
    "--config",
    "config_json",
    envvar="SIMULATA_PARTICIPANT_CONFIG",
    required=True,
    help="Participant config as JSON string.",
)
@click.option(
    "--topic-qos",
    "topic_qos_json",
    envvar="SIMULATA_TOPIC_QOS",
    default="{}",
    help="Topic QoS map as JSON string.",
)
def main(
    controller_url: str | None,
    run_id: str | None,
    config_json: str,
    topic_qos_json: str,
) -> None:
    """Run a single DDS participant as a standalone process."""
    participant_config = json.loads(config_json)
    topic_qos_map = json.loads(topic_qos_json)

    asyncio.run(
        run_participant(
            participant_config=participant_config,
            topic_qos_map=topic_qos_map,
            controller_url=controller_url,
            run_id=run_id,
        )
    )


if __name__ == "__main__":
    main()
