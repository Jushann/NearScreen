"""Check that encoder stalls do not accumulate desktop frames."""
import asyncio
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiortc.mediastreams import MediaStreamError
from host import Desktop


class DesktopCaptureTest(unittest.IsolatedAsyncioTestCase):
    async def test_slow_consumer_gets_latest_frame(self):
        track = Desktop()
        count = 0
        permit = threading.Semaphore(1)
        published = threading.Event()

        def read():
            nonlocal count
            if count == 6:
                published.set()
            if not permit.acquire(timeout=3):
                raise TimeoutError("test capture stalled")
            count += 1
            return count

        track.read_frame = read
        try:
            self.assertEqual(await asyncio.wait_for(track.recv(), 2), 1)
            permit.release(5)
            self.assertTrue(await asyncio.to_thread(published.wait, 2))
            self.assertEqual(await asyncio.wait_for(track.recv(), 2), 6)
            waiting = asyncio.create_task(track.recv())
            await asyncio.sleep(0)
            track.stop()
            with self.assertRaises(MediaStreamError):
                await asyncio.wait_for(waiting, 1)
        finally:
            track.stop()
            permit.release()
            await asyncio.to_thread(track.worker.join, 2)
        self.assertFalse(track.worker.is_alive())
