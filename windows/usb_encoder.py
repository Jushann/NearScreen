"""Low-delay AVC / HEVC / AV1 access units for negotiated USB sessions."""


import asyncio
import re
import subprocess

import av
from video_codecs import open_encoder

class UsbEncoder:
    def __init__(self):
        self.codec = None
        self.config = None
        self.index = 0
        self.geometry=None

    def encode(self, desktop, bounds, size, fps, name="h264_nvenc"):
        if bounds["width"] < bounds["height"]:size=size[::-1]
        scale=min(1,size[0]/bounds["width"],size[1]/bounds["height"])
        width,height=(max(2,int(bounds[key]*scale)//2*2) for key in ("width","height"))
        frame=None
        if bounds.get("hdr",{}).get("active"):
            try:
                if desktop.camera:desktop.release_camera();desktop.geometry=None
                frame=desktop.hdr_surface.read(bounds,width,height,False)
                desktop.color.info="mapped"
            except OSError:
                desktop.color.info="SDR"
                desktop.color.failed="FP16 采集不可用"
        if frame is None:
            pixels=desktop.grab_pixels(bounds)
            frame=av.VideoFrame.from_numpy_buffer(pixels,format="bgra" if pixels.shape[2]==4 else "rgb24")
        config = width, height, fps, name, frame.color_trc==1
        geometry=tuple(bounds[k] for k in ("left","top","width","height"))
        if config != self.config or geometry!=self.geometry:
            bitrate=min(64_000_000,max(4_000_000,width*height*fps//10))
            self.codec=open_encoder(name,width,height,fps,bitrate,mapped=frame.color_trc==1)
            self.config,self.index,self.geometry=config,0,geometry
        frame=frame.reformat(width=width,height=height,format=self.codec.pix_fmt)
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
        self.config=None
        self.buffer.clear()

    async def start(self, bounds, size, fps, codec):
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
                flags=["-aud","1","-profile:v","baseline" if codec=="h264" else "main"] if codec!="av1" else []
                self.process = await asyncio.create_subprocess_exec(
                    await asyncio.to_thread(get_ffmpeg_exe), "-nostdin","-loglevel","error","-init_hw_device",f"d3d11va=usb:{adapter}",
                    "-filter_hw_device","usb","-filter_complex",graph+"[desk]","-map","[desk]",
                    "-c:v",codec+"_nvenc","-preset","p1","-tune","ull","-zerolatency","1","-delay","0",
                    "-bf","0",*flags,"-g",str(fps),"-b:v",str(bitrate),
                    "-flush_packets","1","-f","ivf" if codec=="av1" else codec,"pipe:1",stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                self.output_size = w,h
                return
        raise OSError("Display output unavailable")

    async def read(self,bounds,size,fps,codec="h264"):
        config=(bounds["left"],bounds["top"],bounds["width"],bounds["height"],size,fps,codec)
        if config != self.config:
            await self.close()
            await self.start(bounds,size,fps,codec)
            if codec=="av1":
                header=await self.process.stdout.readexactly(32)
                if header[:4]!=b"DKIF" or header[8:12]!=b"AV01":raise OSError("Invalid IVF")
            self.config=config
        if codec=="av1":
            header=await self.process.stdout.readexactly(12)
            length=int.from_bytes(header[:4],"little")
            if not 0<length<4194304:raise OSError("Invalid access unit")
            unit=await self.process.stdout.readexactly(length)
            # FFmpeg IVF repeats the sequence header on each random access frame.
            prefix=unit[2:] if unit.startswith(b"\x12\x00") else unit
            return bytes([int(bool(prefix) and (prefix[0]>>3)&15==1)])+unit
        # Each NVENC access unit starts with a four-byte Annex B AUD.
        separator=b"\x00\x00\x00\x01"+(b"\x46" if codec=="hevc" else b"\x09")
        while True:
            end=self.buffer.find(separator,5)
            if end>=0:
                unit=bytes(self.buffer[:end])
                del self.buffer[:end]
                key=bool(re.search(b"\x00\x00\x01[\x25\x45\x65]",unit))
                if codec=="hevc":key=bool(re.search(b"\x00\x00\x01[\x26\x28\x2a]",unit))
                return bytes([int(key)])+unit
            chunk=await self.process.stdout.read(65536)
            if not chunk or len(self.buffer)>4*1024*1024:
                raise OSError("No GPU video output")
            self.buffer.extend(chunk)
