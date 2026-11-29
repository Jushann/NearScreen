"""Negotiated RTP playout delay for an interactive desktop video track."""
from aiortc.codecs import HEADER_EXTENSIONS
from aiortc.rtp import HeaderExtensionsMap, pack_header_extensions, unpack_header_extensions
from aiortc.rtcrtpparameters import RTCRtpHeaderExtensionParameters

URI = "http://www.webrtc.org/experiments/rtp-hdrext/playout-delay"


def register():
    if not any(ext.uri == URI for ext in HEADER_EXTENSIONS["video"]):
        HEADER_EXTENSIONS["video"].append(RTCRtpHeaderExtensionParameters(id=5, uri=URI))


class DesktopExtensions(HeaderExtensionsMap):
    max_delay = 5  # 10 ms units; LAN sessions request immediate playout.

    def configure(self, parameters):
        super().configure(parameters)
        self.delay_id = next((ext.id for ext in parameters.headerExtensions if ext.uri == URI), None)

    def set(self, values):
        profile, data = super().set(values)
        if not self.delay_id:
            return profile, data
        # The two 12-bit fields are in 10 ms units: allow 0–50 ms
        # of receiver playout buffering. Other latency is additional.
        delay = bytes((0, 0, self.max_delay))
        if profile == 0xBEDE and self.delay_id <= 14:
            return profile, bytes([(self.delay_id << 4) | 2]) + delay + data
        return pack_header_extensions(unpack_header_extensions(profile,data)+[(self.delay_id,delay)])
