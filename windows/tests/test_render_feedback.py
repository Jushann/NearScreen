import asyncio
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from render_feedback import RenderFeedback


class FeedbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_reported_frames_release_backpressure(self):
        f = RenderFeedback()
        f.sent(42)
        f.shown(42)
        before = time.monotonic() - .12
        f.pending.extend([(0xffffffff, before), (0, before), (1, time.monotonic())])
        waiting = asyncio.create_task(f.wait_for_receiver())
        await asyncio.sleep(0)
        f.shown(100)
        self.assertFalse(waiting.done())
        f.shown(0)
        await asyncio.wait_for(waiting, .1)
        self.assertEqual([ts for ts, _ in f.pending], [1])

    async def test_missing_feedback_allows_probe(self):
        f = RenderFeedback()
        now = time.monotonic()
        f.pending.extend([(1, now-.4), (2, now-.3), (3, now-.2)])
        await asyncio.wait_for(f.wait_for_receiver(), .05)
        f.last_report = now-.1
        await asyncio.wait_for(f.wait_for_receiver(), .05)

    async def test_small_backlog_sends_fresh_frames_between_reports(self):
        f = RenderFeedback()
        now = time.monotonic()
        f.last_report = now - .03
        f.pending.extend([(10, now-.12), (11, now-.08), (12, now-.045)])
        await asyncio.wait_for(f.wait_for_receiver(), .02)
        self.assertEqual(len(f.pending), 3)
