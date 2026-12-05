import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from host import Desktop
from stun_selection import ALTERNATE, DEFAULT, select_stun


class WanTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_and_disabled_stun_need_no_probe(self):
        with patch("stun_selection.binding_probe", new_callable=AsyncMock) as probe:
            for uri in ("", "stun:example.test:3478"):
                self.assertEqual(await select_stun(uri), uri)
            probe.assert_not_called()

    async def test_alternate_can_win_while_default_is_unreachable(self):
        async def probe(uri):
            if uri == DEFAULT:
                await asyncio.sleep(10)
            return uri
        with patch("stun_selection.binding_probe", probe):
            self.assertEqual(await asyncio.wait_for(select_stun(DEFAULT), .2), ALTERNATE)

    def test_high_fps_reduces_and_recovers_without_changing_request(self):
        track = Desktop()
        track.configure("720p", 90)
        track.output_size = (1280, 720)
        for _ in range(3):
            track.adapt_wan(45, .05)
        self.assertEqual(track.wan_height, 540)
        for _ in range(15):
            track.adapt_wan(89, 0)
        self.assertIsNone(track.wan_height)
        self.assertEqual(track.settings, ("720p", 90))
        track.configure("native", 120)
        for _ in range(4):
            track.adapt_wan(25, .08)
        self.assertIsNone(track.wan_height)
