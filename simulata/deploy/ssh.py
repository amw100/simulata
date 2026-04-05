"""SSH deploy target — stub for future implementation."""

from __future__ import annotations

from .target import DeployTarget


class SshTarget(DeployTarget):
    """Deploy participants via SSH to remote hosts (not yet implemented)."""

    async def deploy(self, participant_name: str, config: dict) -> None:
        raise NotImplementedError("SSH deployment not yet implemented")

    async def teardown(self, participant_name: str) -> None:
        raise NotImplementedError("SSH deployment not yet implemented")

    async def health_check(self, participant_name: str) -> bool:
        raise NotImplementedError("SSH deployment not yet implemented")
