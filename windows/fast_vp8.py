"""Low-latency VP8 encoding for high-resolution desktop sharing."""
import os
import time
from fractions import Fraction

import av
from aiortc.codecs.vpx import Vp8Encoder


class DesktopVP8(Vp8Encoder):
    def __init__(self):
        super().__init__()
        self.last_reconfigure = 0

    @Vp8Encoder.target_bitrate.setter
    def target_bitrate(self, requested):
        codec = self.codec
        if codec:
            # Reopening libvpx forces a large intra frame. Ignore small upward
            # REMB probes, but always honor bandwidth reductions immediately.
            if requested > self.target_bitrate and (requested < self.target_bitrate * 1.35
                    or time.monotonic() - self.last_reconfigure < 5):
                return
        Vp8Encoder.target_bitrate.fset(self, requested)

    def encode(self, frame, force_keyframe=False):
        rate = self.target_bitrate
        codec = self.codec
        if (codec is None or (codec.width, codec.height) != (frame.width, frame.height)
                or abs(codec.bit_rate - rate) > codec.bit_rate * 0.1):
            codec = av.CodecContext.create("libvpx", "w")
            codec.width, codec.height = frame.width, frame.height
            codec.pix_fmt = "yuv420p"
            codec.time_base = Fraction(1, 90000)
            codec.bit_rate = rate
            codec.thread_count = min(16 if frame.width >= 2560 else 8, os.cpu_count() or 1)
            codec.gop_size = 3000
            codec.qmin, codec.qmax = 2, 56
            codec.options = {
                "deadline": "realtime", "cpu-used": "-12" if frame.width >= 2560 else "-8", "lag-in-frames": "0",
                "noise-sensitivity": "0", "partitions": "3", "static-thresh": "1",
                "bufsize": str(rate), "minrate": str(rate), "maxrate": str(rate),
                "overshoot-pct": "15", "undershoot-pct": "100",
            }
            self.last_reconfigure = time.monotonic()
            self.codec = codec
        return super().encode(frame, force_keyframe)
