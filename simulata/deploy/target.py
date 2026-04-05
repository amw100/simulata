"""Abstract deploy target for running participants on different hosts."""

from __future__ import annotations

from abc import ABC, abstractmethod


class DeployTarget(ABC):
    """Where and how to run a DDS participant."""

    @abstractmethod
    async def deploy(self, participant_name: str, config: dict) -> None:
        """Deploy a participant with the given config."""

    @abstractmethod
    async def teardown(self, participant_name: str) -> None:
        """Tear down a deployed participant."""

    @abstractmethod
    async def health_check(self, participant_name: str) -> bool:
        """Check if a deployed participant is healthy."""
