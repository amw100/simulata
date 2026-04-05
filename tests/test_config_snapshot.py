"""Tests for _build_config_snapshot and WsBroadcaster."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from simulata.api.server import WsBroadcaster, _build_config_snapshot
from simulata.dds_profile.parser import parse_xml

FIXTURES = Path(__file__).parent / "fixtures"


class TestBuildConfigSnapshot:
    """Verify _build_config_snapshot produces the format SimulationGraph expects."""

    def test_multi_domain_snapshot(self):
        xml = (FIXTURES / "multi_domain.xml").read_text()
        profile = parse_xml(xml)
        snap = _build_config_snapshot(profile)

        # Must have topics and participants keys
        assert "topics" in snap
        assert "participants" in snap

        topic_names = {t["name"] for t in snap["topics"]}
        assert topic_names == {"NavPosition", "NavHeartbeat", "WeaponState", "WeaponHeartbeat"}

        part_names = {p["name"] for p in snap["participants"]}
        assert part_names == {"NavComputer", "DisplayConsole", "WeaponController", "WeaponDisplay"}

        # NavComputer should have 2 writers, 0 readers
        nav = next(p for p in snap["participants"] if p["name"] == "NavComputer")
        assert len(nav["writers"]) == 2
        assert len(nav["readers"]) == 0
        writer_topics = {w["topic"] for w in nav["writers"]}
        assert writer_topics == {"NavPosition", "NavHeartbeat"}

        # DisplayConsole should have 0 writers, 2 readers
        display = next(p for p in snap["participants"] if p["name"] == "DisplayConsole")
        assert len(display["writers"]) == 0
        assert len(display["readers"]) == 2

    def test_snapshot_empty_profile(self):
        """Empty profile should produce empty lists, not crash."""
        from simulata.dds_profile.models import DdsProfile

        profile = DdsProfile()
        snap = _build_config_snapshot(profile)
        assert snap == {"topics": [], "participants": []}


class TestWsBroadcaster:
    """Verify queue-based broadcaster doesn't create per-event tasks."""

    @pytest.mark.asyncio
    async def test_broadcast_delivers_to_clients(self):
        broadcaster = WsBroadcaster()
        ws1 = AsyncMock()
        ws2 = AsyncMock()
        broadcaster.add_client(ws1)
        broadcaster.add_client(ws2)

        broadcaster.broadcast('{"type":"event","data":"test"}')
        # Let sender tasks run
        await asyncio.sleep(0.05)

        ws1.send_text.assert_called_with('{"type":"event","data":"test"}')
        ws2.send_text.assert_called_with('{"type":"event","data":"test"}')

        broadcaster.remove_client(ws1)
        broadcaster.remove_client(ws2)

    @pytest.mark.asyncio
    async def test_remove_client_stops_delivery(self):
        broadcaster = WsBroadcaster()
        ws = AsyncMock()
        broadcaster.add_client(ws)
        broadcaster.remove_client(ws)

        broadcaster.broadcast('{"msg":"after_remove"}')
        await asyncio.sleep(0.05)

        ws.send_text.assert_not_called()

    @pytest.mark.asyncio
    async def test_broadcast_high_volume(self):
        """5000 messages should be batched, not create 5000 tasks."""
        broadcaster = WsBroadcaster()
        ws = AsyncMock()
        broadcaster.add_client(ws)

        for i in range(5000):
            broadcaster.broadcast(f'{{"seq":{i}}}')

        await asyncio.sleep(0.5)

        # All 5000 messages should have been delivered
        assert ws.send_text.call_count == 5000
        broadcaster.remove_client(ws)

    @pytest.mark.asyncio
    async def test_full_queue_drops_client(self):
        """Client with full queue should be removed, not block others."""
        # Use a small queue to make the test fast
        broadcaster = WsBroadcaster()

        # Slow client that blocks forever on send
        slow_ws = AsyncMock()
        slow_ws.send_text = AsyncMock(side_effect=lambda _: asyncio.sleep(1000))
        broadcaster.add_client(slow_ws)

        # Override the queue maxsize to be tiny for this test
        import asyncio as aio
        small_q = aio.Queue(maxsize=10)
        old_task = broadcaster._tasks[slow_ws]
        old_task.cancel()
        broadcaster._clients[slow_ws] = small_q
        broadcaster._tasks[slow_ws] = asyncio.create_task(broadcaster._sender(slow_ws, small_q))

        # Flood past the small queue capacity
        for i in range(20):
            broadcaster.broadcast(f'{{"seq":{i}}}')

        # Slow client should have been removed due to full queue
        assert slow_ws not in broadcaster._clients
