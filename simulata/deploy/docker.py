"""Docker deploy target — stub for future implementation."""

from __future__ import annotations

from .target import DeployTarget


class DockerTarget(DeployTarget):
    """Deploy participants as Docker containers (not yet implemented)."""

    async def deploy(self, participant_name: str, config: dict) -> None:
        raise NotImplementedError("Docker deployment not yet implemented")

    async def teardown(self, participant_name: str) -> None:
        raise NotImplementedError("Docker deployment not yet implemented")

    async def health_check(self, participant_name: str) -> bool:
        raise NotImplementedError("Docker deployment not yet implemented")
