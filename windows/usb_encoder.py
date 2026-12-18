"""Low-delay H.264 access units for negotiated USB sessions."""
from fractions import Fraction

import asyncio
import re
import subprocess

import av

class UsbEncoder:
    def __init__(self):
        self.codec = None
        self.config = None
        self.index = 0

    def encode(self, desktop, bounds, size, fps):
        pixels = desktop.grab_pixels(bounds)
        frame = av.VideoFrame.from_numpy_buffer(pixels, format="bgra" if pixels.shape[2] == 4 else "rgb24")
        if frame.width < frame.height:
            size = size[::-1]
        scale = min(1, size[0] / frame.width, size[1] / frame.height)
        width, height = (max(2, int(n * scale) // 2 * 2) for n in (frame.width, frame.height))
        config = width, height, fps
        if config != self.config:
            codec = av.CodecContext.create("h264_nvenc", "w")
            codec.width, codec.height = width, height
            codec.pix_fmt = "bgra"
            codec.time_base = Fraction(1, fps)
            codec.framerate = Fraction(fps)
            codec.bit_rate = min(64_000_000, max(4_000_000, width * height * fps // 10))
            codec.gop_size = fps
            codec.max_b_frames = 0
            codec.options = {"preset":"p1", "tune":"ull", "zerolatency":"1", "delay":"0", "profile":"baseline"}
            codec.open()
            self.codec, self.config, self.index = codec, config, 0
        frame = frame.reformat(width=width, height=height, format="bgra")
        frame.pts = self.index
        self.index += 1
        packets = self.codec.encode(frame)
        if not packets:
            return None
        return bytes([int(packets[0].is_keyframe)]) + b"".join(bytes(p) for p in packets)

class GpuDesktop:
    """Keep captured textures on the selected adapter through scaling and NVENC."""
    def __init__(self):
        self.process = None
        self.config = None
        self.buffer = bytearray()
        self.output_size = None

    async def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
            await process.communicate()
        self.buffer.clear()

    async def start(self, bounds, size, fps):
        import dxcam
        from imageio_ffmpeg import get_ffmpeg_exe
        if bounds["width"] < bounds["height"]:
            size = size[::-1]
        scale = min(1, size[0]/bounds["width"], size[1]/bounds["height"])
        w,h = (max(2, int(bounds[key]*scale)//2*2) for key in ("width","height"))
        for adapter, outputs in enumerate(getattr(dxcam, "__factory").outputs):
            for index, output in enumerate(outputs):
                output.update_desc()
                rect = output.desc.DesktopCoordinates
                if not output.attached_to_desktop or (rect.left,rect.top,rect.right-rect.left,rect.bottom-rect.top) != tuple(bounds[k] for k in ("left","top","width","height")):
                    continue
                graph = f"ddagrab=output_idx={index}:framerate={fps}:draw_mouse=1"
                if (w,h) != (bounds["width"],bounds["height"]):
                    graph += f",hwdownload,format=bgra,scale={w}:{h}:flags=fast_bilinear,format=nv12"
                bitrate = min(64_000_000,max(4_000_000,w*h*fps//10))
                self.process = await asyncio.create_subprocess_exec(
                    await asyncio.to_thread(get_ffmpeg_exe), "-nostdin","-loglevel","error","-init_hw_device",f"d3d11va=usb:{adapter}",
                    "-filter_hw_device","usb","-filter_complex",graph+"[desk]","-map","[desk]",
                    "-c:v","h264_nvenc","-preset","p1","-tune","ull","-zerolatency","1","-delay","0",
                    "-bf","0","-aud","1","-g",str(fps),"-b:v",str(bitrate),"-profile:v","baseline",
                    "-flush_packets","1","-f","h264","pipe:1",stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                self.output_size = w,h
                return
        raise OSError("Display output unavailable")

    async def read(self,bounds,size,fps):
        config=(bounds["left"],bounds["top"],bounds["width"],bounds["height"],size,fps)
        if config != self.config:
            await self.close()
            await self.start(bounds,size,fps)
            self.config=config
        # Each NVENC access unit starts with a four-byte Annex B AUD.
        separator=b"\x00\x00\x00\x01\x09"
        while True:
            end=self.buffer.find(separator,5)
            if end>=0:
                unit=bytes(self.buffer[:end])
                del self.buffer[:end]
                key=bool(re.search(b"\x00\x00\x01[\x25\x45\x65]",unit))
                return bytes([int(key)])+unit
            chunk=await self.process.stdout.read(65536)
            if not chunk or len(self.buffer)>4*1024*1024:
                raise OSError("No GPU video output")
            self.buffer.extend(chunk)
