"""One explicitly authorized desktop session over a physical ADB transport."""
import asyncio
import io
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from PIL import Image
from usb_encoder import UsbEncoder, GpuDesktop
import av
from session_v2 import Extensions
from video_codecs import order, decoder_limit, select_backend


async def adb_service(reader, writer, service):
    data = service.encode("ascii")
    writer.write(f"{len(data):04x}".encode() + data)
    await writer.drain()
    if await reader.readexactly(4) != b"OKAY":
        raise OSError("请确认只连接了一部已授权 USB 调试的手机，且手机上的连接码仍然有效。")


USB_SIZES = {"360p": (640, 360), "720p": (1280, 720), "1080p": (1920, 1080), "2K": (2560, 1440)}


def jpeg_frame(desktop, bounds, quality):
    pixels = desktop.grab_pixels(bounds)
    if pixels.shape[2] == 4:
        image = Image.frombytes("RGB", (bounds["width"], bounds["height"]), pixels.tobytes(), "raw", "BGRX")
    else:
        image = Image.fromarray(pixels)
    size = USB_SIZES[quality]
    image.thumbnail(size if image.width >= image.height else size[::-1], Image.Resampling.BILINEAR)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=77)
    return out.getvalue()


async def share(host, code, mouse, keyboard, desktop_factory):
    result = "USB 已结束"
    writer = None
    worker = ThreadPoolExecutor(max_workers=1)
    desktop = desktop_factory()
    quality, requested = "720p", 30
    reported = None
    negotiated = False
    try:
        bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "platform-tools" / "adb.exe"
        adb = str(bundled) if bundled.is_file() else shutil.which("adb")
        if not adb:
            from importlib.util import find_spec
            spec = find_spec("adbutils")
            if spec and spec.origin:
                candidate = Path(spec.origin).parent / "binaries" / "adb.exe"
                if candidate.is_file():adb = str(candidate)
        if not adb:
            raise OSError("找不到 ADB，请安装 Android Platform Tools 或使用完整版电脑端。")
        # The session uses the local default ADB server exclusively.
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", 5037, limit=16384)
        except ConnectionRefusedError:
            await asyncio.to_thread(subprocess.run, [adb, "-H", "127.0.0.1", "-P", "5037", "start-server"],
                                    timeout=10, check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            reader, writer = await asyncio.open_connection("127.0.0.1", 5037, limit=16384)
        async with asyncio.timeout(8):
            await adb_service(reader, writer, "host:transport-usb")
            await adb_service(reader, writer, "localabstract:nearscreen.usb."+code)
            if await reader.readline() != b"NearScreenUSB1\n":
                raise OSError("手机端协议不兼容")
        host.usb_live = True
        host.started = time.monotonic()
        host.peer_name = "USB 调试手机"
        host.status.set("已授权本次 USB 控制")
        host.audit("USB 控制已授权")
        jpeg_ack = asyncio.Event()
        avc_credit = asyncio.Semaphore(16)
        accelerated = False
        failed = False
        encoder = UsbEncoder()
        gpu = GpuDesktop()
        gpu_failed = False
        bounds = host.current_display()
        def send_extension(raw):
            data=raw.encode("utf-8")
            writer.write((-2001).to_bytes(4,"big",signed=True)+len(data).to_bytes(4,"big")+data)
        ext=Extensions(host,send_extension,lambda:host.usb_live and host.ext is ext and not writer.is_closing(),True)
        host.ext=ext
        class CableColor:
            @property
            def readyState(self):return "open" if ext.allowed() else "closed"
            @property
            def bufferedAmount(self):return writer.transport.get_write_buffer_size()
            def send(self,block):
                writer.write((-2002).to_bytes(4,"big",signed=True)+len(block).to_bytes(4,"big")+block)
        ext.color.channel=CableColor()
        desktop.color=ext.color
        caps=None
        selected_config=None
        encoder_name="h264_nvenc"
        codec="h264"
        max_rate=240

        async def controls():
            nonlocal quality, requested, negotiated, reported, accelerated, caps
            while True:
                line = await reader.readline()
                if not line:
                    raise EOFError()
                if line == b"OK\n":
                    jpeg_ack.set()
                    continue
                if line in (b"AVC_OK\n", b"AVC_OK4\n"):
                    for _ in range(4 if line == b"AVC_OK4\n" else 1):
                        avc_credit.release()
                    continue
                event = json.loads(line)
                if not isinstance(event, dict):
                    continue
                kind = event.get("type")
                if kind=="ns":
                    if event.get("op")=="hello" and event.get("v")==2:
                        caps=event.get("decode",{})
                        ext.preference=event.get("codec","auto")
                    ext.handle(event)
                    if event.get("op")=="videoError":
                        for _ in range(8):avc_credit.release()
                    continue
                if kind == "usbAvc" and not accelerated and not failed:
                    accelerated = True
                if kind == "usbJpeg" and accelerated:
                    accelerated = False
                    avc_credit.release()
                if kind == "usbStreamSettings" and isinstance(event.get("quality"), str) and event["quality"] in USB_SIZES:
                    rate = event.get("fps")
                    if type(rate) is int and 30 <= rate <= 240:
                        quality, requested = event["quality"], rate
                        negotiated, reported = True, None
                if host.transfers.choosing:continue
                if kind=="leftRelease":
                    host.release_left()
                if kind in ("move","click","right","up","down","leftPress") and not host.display_input_ready:continue
                if host.cfg["mouse"] and kind=="leftPress" and not host.left_held:
                    if mouse(json.dumps({**event,"type":"move"}),bounds):
                        import ctypes
                        ctypes.windll.user32.mouse_event(2,0,0,0,0)
                        host.left_held=True
                if host.cfg["mouse"] and kind in ("move","click","right","up","down"):
                    mouse(line.decode(),bounds)
                if host.cfg["keyboard"] and kind in ("imeText","keyStroke"):
                    keyboard(event)

        async def video():
            nonlocal bounds, reported, accelerated, failed, gpu_failed
            nonlocal selected_config,encoder_name,codec,max_rate
            deadline = time.monotonic()
            sample_start=deadline
            frames=payload_bytes=0
            while True:
                target=host.current_display()
                if not target:raise OSError("没有可用显示器")
                fps = min(requested, host.cfg["cap"], 240)
                pref=ext.preference if ext.preference!="auto" else host.cfg["codec"]
                source_hdr=bool(target.get("hdr",{}).get("active"))
                config=(source_hdr,quality,fps,pref,target["id"],target["width"],target["height"],frozenset(ext.rejected))
                if accelerated and caps is not None and config!=selected_config:
                    w,h=target["width"],target["height"]
                    limits=USB_SIZES[quality] if w>=h else USB_SIZES[quality][::-1]
                    scale=min(1,limits[0]/w,limits[1]/h)
                    w,h=(max(2,int(v*scale)//2*2) for v in (w,h))
                    for candidate in order(pref):
                        if candidate=="vp8" or candidate in ext.rejected:continue
                        limit=decoder_limit(caps,candidate,w,h)
                        if limit<30:continue
                        name=await asyncio.to_thread(select_backend,candidate,w,h,min(limit,fps))
                        if name:
                            encoder_name,codec,max_rate=name,candidate,limit
                            gpu_failed=not name.endswith("_nvenc")
                            break
                    else:
                        accelerated=False
                        failed=True
                    selected_config=config
                fps=min(fps,max_rate)
                bounds=target
                if negotiated and reported != (quality, fps):
                    packed = (list(USB_SIZES).index(quality) + 1) * 256 + fps
                    writer.write((-packed).to_bytes(4, "big", signed=True))
                    reported = quality, fps
                frame=None
                if source_hdr:
                    if gpu.process is not None:await gpu.close()
                    gpu_failed=True
                    desktop.target=bounds
                    if ext.color.desired():
                        if desktop.settings!=(quality,fps):desktop.configure(quality,fps)
                        def send_hdr():
                            image=desktop.read_frame()
                            if image.format.name!="p010le":return False
                            ext.color.submit(image,bounds)
                            return True
                        if await host.loop.run_in_executor(worker,send_hdr):
                            if time.monotonic()-sample_start>=1:
                                ext.color.sample()
                                frames=payload_bytes=0
                                sample_start=time.monotonic()
                            encoder.config=None
                            await asyncio.wait_for(writer.drain(),5)
                            continue
                else:
                    ext.color.info="SDR"
                    if desktop.hdr_surface.pointer:await host.loop.run_in_executor(worker,desktop.hdr_surface.close)
                if accelerated:
                    async with asyncio.timeout(10):
                        await avc_credit.acquire()
                    try:
                        frame = None
                        if not gpu_failed:
                            try:
                                async with asyncio.timeout(6):
                                    frame = await gpu.read(bounds, USB_SIZES[quality], fps, codec)
                            except (OSError, TimeoutError, ImportError, RuntimeError, asyncio.IncompleteReadError):
                                await gpu.close()
                                gpu_failed = True
                        if gpu_failed:
                            frame = await host.loop.run_in_executor(worker, encoder.encode, desktop, bounds, USB_SIZES[quality], fps,encoder_name)
                    except (ValueError, av.FFmpegError,RuntimeError):
                        if caps is not None:
                            ext.rejected.add(codec)
                            avc_credit.release()
                            continue
                        accelerated, failed = False, True
                    else:
                        if frame:
                            if codec!="h264":
                                frame=bytes([frame[0]|(2 if codec=="hevc" else 4)])+frame[1:]
                            writer.write((-2000).to_bytes(4, "big", signed=True) + len(frame).to_bytes(4,"big") + frame)
                        else:
                            avc_credit.release()
                if not accelerated:
                    if gpu.process is not None:
                        await gpu.close()
                    frame = await host.loop.run_in_executor(worker, jpeg_frame, desktop, bounds, quality)
                    jpeg_ack.clear()
                    writer.write(len(frame).to_bytes(4,"big")+frame)
                    async with asyncio.timeout(10):
                        await writer.drain()
                        await jpeg_ack.wait()
                async with asyncio.timeout(10):
                    await writer.drain()
                if frame:
                    host.display_ready(bounds)
                    frames+=1
                    payload_bytes+=len(frame)
                now=time.monotonic()
                span=now-sample_start
                if span>=1:
                    dims=(gpu.output_size if not gpu_failed else (encoder.config or ())[:2]) if accelerated else None
                    host.metric_values=(f"{frames/span:.1f}",f"{dims[0]}×{dims[1]}" if dims else "N/A",
                                        f"{payload_bytes*8/span/1e6:.2f} Mbps","N/A","N/A",encoder_name if accelerated else "JPEG")
                    frames=payload_bytes=0
                    sample_start=now
                if accelerated and not gpu_failed:
                    continue  # DXGI already clocks the capture source.
                deadline = max(time.monotonic(), deadline + 1/fps)
                await asyncio.sleep(max(0, deadline - time.monotonic()))
        tasks = [asyncio.create_task(controls()), asyncio.create_task(video())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            # Notify the phone before waiting for capture and encoder shutdown.
            writer.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await gpu.close()
    except (EOFError, ConnectionError):
        result = "USB 已断开"
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
        result = "USB 连接失败，请检查数据线、调试授权和连接码。" if not str(error) else "USB 连接失败："+str(error)[:120]
    finally:
        worker.submit(desktop.release_camera)
        worker.submit(desktop.hdr_surface.close)
        worker.shutdown(wait=False)
        if writer:
            writer.close()
        if host.usb_task is asyncio.current_task():
            host.usb_task = None
            host.stop(result)


def start(host, code, mouse, keyboard, desktop_factory):
    if not re.fullmatch("[0-9]{8}", code.strip()):
        host.ui.dialog("USB 控制", "请输入手机正在显示的八位连接码。")
        return
    if host.pc or host.usb_task or host.paused or host.ui.prompt:
        host.ui.dialog("USB 控制", "请结束当前会话或授权请求，并恢复共享后再连接。")
        return
    host.status.set("正在连接 USB 手机…")
    host.usb_task = host.loop.create_task(share(host, code.strip(), mouse, keyboard, desktop_factory))
