"""Local deploy target — runs participants in the same process."""

from __future__ import annotations

import logging

from .target import DeployTarget

logger = logging.getLogger(__name__)


class LocalTarget(DeployTarget):
    """Deploy participants locally (in-process via the simulation engine)."""

    def __init__(self) -> None:
        self._deployed: set[str] = set()

    async def deploy(self, participant_name: str, config: dict) -> None:
        logger.info("LocalTarget: deploying %s", participant_name)
        self._deployed.add(participant_name)

    async def teardown(self, participant_name: str) -> None:
        logger.info("LocalTarget: tearing down %s", participant_name)
        self._deployed.discard(participant_name)

    async def health_check(self, participant_name: str) -> bool:
        return participant_name in self._deployed
