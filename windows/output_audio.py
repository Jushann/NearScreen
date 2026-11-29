import asyncio
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pyaudiowpatch as pa
from aiortc import AudioStreamTrack
from av import AudioFrame, AudioResampler


class OutputAudio(AudioStreamTrack):
    """Capture only the Windows default playback endpoint through WASAPI loopback."""

    def __init__(self, permitted, report):
        super().__init__()
        self.permitted = permitted
        self.report = report
        self.enabled = False
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.api = self.stream = None
        self.clock_origin = None
        self.samples = 0
        self.rate = 48000
        self.resampler = None

    def release(self):
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.api:
            self.api.terminate()
            self.api = None

    def read(self):
        if not self.stream:
            self.api = pa.PyAudio()
            endpoint = self.api.get_default_wasapi_loopback()
            self.rate = int(endpoint["defaultSampleRate"])
            self.resampler = AudioResampler(format="s16",layout="stereo",rate=48000)
            self.channels = min(2, endpoint["maxInputChannels"])
            self.stream = self.api.open(format=pa.paInt16, channels=self.channels,
                rate=self.rate, input=True, input_device_index=endpoint["index"])
        size = self.rate // 50
        frame = AudioFrame(format="s16", layout="stereo" if self.channels == 2 else "mono", samples=size)
        frame.planes[0].update(self.stream.read(size, exception_on_overflow=False))
        frame.sample_rate = self.rate
        frames = self.resampler.resample(frame)
        return frames[0] if frames else None

    async def recv(self):
        loop = asyncio.get_running_loop()
        if self.clock_origin is None:self.clock_origin = loop.time()
        frame = None
        if self.enabled and self.permitted():
            try:
                frame = await loop.run_in_executor(self.worker, self.read)
            except (OSError, ValueError, RuntimeError, StopIteration):
                self.enabled = False
                self.report(False, "无法打开电脑默认播放设备")
            if frame and not (self.enabled and self.permitted()):
                frame = None
        if frame is None:
            if self.api:
                await loop.run_in_executor(self.worker, self.release)
            # Pace silence by its sample clock. Sleeping 20 ms *after* every
            # encode/send makes audio progressively late and WebRTC holds video
            # back to keep the two streams synchronized, even while muted.
            deadline = self.clock_origin + self.samples / 48000
            await asyncio.sleep(max(0, deadline - loop.time()))
            frame = AudioFrame(format="s16", layout="stereo", samples=960)
            frame.planes[0].update(bytes(frame.samples * 4))
            frame.sample_rate = 48000
        frame.time_base = Fraction(1, frame.sample_rate)
        elapsed_samples = round((loop.time() - self.clock_origin) * frame.sample_rate)
        if elapsed_samples - self.samples > frame.sample_rate // 10:
            self.samples = elapsed_samples
        frame.pts = self.samples
        self.samples += frame.samples
        return frame

    def stop(self):
        if self.readyState == "live":
            super().stop()
            self.worker.submit(self.release)
            self.worker.shutdown(wait=False)
