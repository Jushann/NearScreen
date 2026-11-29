"""Bound unpresented LAN video without queueing capture frames."""
import asyncio
from collections import deque
import time


class RenderFeedback:
    def __init__(self):
        self.pending = deque(maxlen=256)
        self.progress = asyncio.Event()
        self.last_report = None

    def sent(self, timestamp):
        self.pending.append((timestamp, time.monotonic()))

    def shown(self, timestamp):
        if type(timestamp) is not int or not 0 <= timestamp <= 0xffffffff:
            return
        if not any(ts == timestamp for ts, _ in self.pending):
            return
        while self.pending.popleft()[0] != timestamp:
            pass
        self.last_report = time.monotonic()
        self.progress.set()

    async def wait_for_receiver(self):
        while self.last_report is not None and len(self.pending) >= 3:
            now = time.monotonic()
            if now - self.last_report >= 1 or now - self.pending[0][1] < .09:
                return
            # Send a fresh probe when a dropped frame needs a successor to decode.
            # Hidden videos and peers without presentation feedback run normally.
            # The control-channel round trip includes reporting and input traffic.
            # A fixed 150 ms pause makes a moving title bar jump even when the
            # decoder is keeping up. Pace fresh probes at 30 Hz for small backlogs
            # and back off progressively if the receiver still falls behind.
            oldest_age = now - self.pending[0][1]
            interval = min(.15, max(1 / 30, oldest_age / 5))
            timeout = interval - (now - self.pending[-1][1])
            if timeout <= 0:
                return
            self.progress.clear()
            try:
                await asyncio.wait_for(self.progress.wait(), timeout)
            except asyncio.TimeoutError:
                return
