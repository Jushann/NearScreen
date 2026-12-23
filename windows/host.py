import asyncio
import ctypes
import json
import math
import time
import threading
import tkinter as tk
import ipaddress
import os
import sys
import winreg
import subprocess
from pathlib import Path
from urllib.parse import urlparse
import displays
import ifaddr
import customtkinter
from cursor_shape import share_cursor
import usb_control
from stun_selection import select_stun
from render_feedback import RenderFeedback
from fast_vp8 import DesktopVP8
import video_codecs
import av
from privacy import Privacy
from hdr import Surface
from voice import Voice
from session_v2 import Extensions
from transfers import Transfers
from desktop_playout import DesktopExtensions, register as register_playout_delay
from session_tools import SessionTools
from device_cover import wallpaper
from remote_keyboard import dispatch as keyboard_dispatch
from ctypes.wintypes import POINT
from PIL import ImageGrab
from output_audio import OutputAudio
from touch_input import TouchInput
from pairing import Pairing
from preferences import Preferences
from dashboard import Dashboard
from fractions import Fraction
import mss
import numpy as np
from aiortc.codecs import vpx
from aiortc.mediastreams import MediaStreamError

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from av.video.reformatter import VideoReformatter
from av import VideoFrame
from aiortc import RTCRtpSender
from trusted import Trust


user32 = ctypes.windll.user32
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except AttributeError:
    user32.SetProcessDPIAware()
STUN = "stun:stun.l.google.com:19302"


# aiortc 1.16 bounds VP8's adaptive encoder by these module-level limits.
register_playout_delay()
vpx.DEFAULT_BITRATE = 2_500_000
vpx.MAX_BITRATE = 48_000_000
HEIGHTS = {"360p":360, "720p":720, "1080p":1080, "2K":1440, "4K":2160, "native":None}


class Desktop(VideoStreamTrack):
    def __init__(self):
        super().__init__()
        self.settings = ("720p", 30)
        self.color=None
        self.hdr_surface=Surface()
        self.hdr_cooldown=0
        self.privacy_check=False
        self.private_samples=0
        self.worker = None
        self.finished = threading.Event()
        self.frame_lock = threading.Lock()
        self.latest = None
        self.waiter = None
        self.capture_error = None
        self.capture = None
        self.camera = None
        self.geometry = None
        self.startup_pixels = None
        self.converter = VideoReformatter()
        self.capture_method = "GDI"
        self.monitor = 0
        self.decoder_cap=240
        self.bounds = self.target = self.captured = None
        self.can_send = None
        self.feedback = None
        self.wan_height = None
        self.slow_samples = self.fast_samples = 0
        self.output_size = None
        self.deadline = 0
        self.origin = time.perf_counter()

    def configure(self, quality, fps):
        if not isinstance(quality,str) or quality not in HEIGHTS or type(fps) is not int or not 30 <= fps <= 240:
            return False
        if self.settings != (quality, fps):
            self.wan_height = None
            self.slow_samples = self.fast_samples = 0
        self.settings = quality, fps
        return True

    def adapt_wan(self, delivered, loss):
        quality, target = self.settings
        if target <= 60 or quality == "native" or not self.output_size:
            return
        ceiling = HEIGHTS[quality]
        if self.bounds:
            ceiling = min(ceiling, self.bounds["width"], self.bounds["height"])
        levels = [h for h in (360, 540, 720, 900, 1080, 1440, 2160) if h < ceiling] + [ceiling]
        current = min(self.wan_height or ceiling, ceiling)
        slow = delivered < min(target * .85, 70) or loss > .04
        fast = delivered >= target * .93 and loss < .01
        self.slow_samples = self.slow_samples + 1 if slow else 0
        self.fast_samples = self.fast_samples + 1 if fast else 0
        if self.slow_samples >= 3:
            self.wan_height = max((h for h in levels if h < current), default=current)
            self.slow_samples = 0
        elif self.fast_samples >= 15:
            higher = next((h for h in levels if h > current), ceiling)
            self.wan_height = higher if higher < ceiling else None
            self.fast_samples = 0

    def grab_pixels(self, monitor):
        geometry = tuple(monitor[k] for k in ("left","top","width","height"))
        if self.geometry != geometry:
            self.release_camera()
            self.geometry = geometry
            self.startup_pixels = None
            try:
                import dxcam
                # Match desktop coordinates across adapters, including negative origins.
                # The output descriptors come from the pinned DXcam 0.3 factory.
                for device, outputs in enumerate(getattr(dxcam, "__factory").outputs):
                    for index, output in enumerate(outputs):
                        output.update_desc()
                        rect = output.desc.DesktopCoordinates
                        if output.attached_to_desktop and geometry == (rect.left,rect.top,rect.right-rect.left,rect.bottom-rect.top):
                            self.camera = dxcam.create(device_idx=device,output_idx=index,
                                output_color="BGRA",processor_backend="numpy")
                            break
                    if self.camera is not None:break
            except Exception:
                self.release_camera()
        if self.camera is not None:
            try:
                pixels = self.camera.grab(copy=False,new_frame_only=False)
                if pixels is not None and pixels.shape[:2] == (geometry[3],geometry[2]):
                    self.startup_pixels = None
                    self.capture_method = "DXGI"
                    return pixels
                if pixels is None and self.startup_pixels is not None:
                    return self.startup_pixels
                if pixels is not None:self.release_camera()
            except Exception:
                self.release_camera()
        self.capture_method = "GDI"
        # CAPTUREBLT can momentarily suppress the hardware pointer during
        # layered-window capture. Request an ordinary desktop copy on fallback.
        x, y, width, height = geometry
        image = ImageGrab.grab(bbox=(x, y, x + width, y + height),
                               all_screens=True, include_layered_windows=False)
        pixels = np.asarray(image)
        if self.camera is not None:
            self.startup_pixels = pixels
        return pixels

    def release_camera(self):
        if self.camera is not None:
            camera,self.camera=self.camera,None
            try:
                camera.release()
            except OSError:
                pass

    def read_frame(self):
        quality, fps = self.settings
        fps=min(fps,self.color.max_rate if self.color and self.color.info=="PQ" else self.decoder_cap)
        now = time.perf_counter()
        if self.deadline > now:
            time.sleep(self.deadline - now)
        captured_at = time.perf_counter()
        # Preserve cadence across small timer overruns. Never queue missed frames.
        interval = 1 / fps
        self.deadline += interval
        if self.deadline < captured_at + interval / 2:
            self.deadline = captured_at + interval
        chosen = self.target
        if not chosen:
            if self.capture is None:self.capture=mss.MSS()
            monitors=self.capture.monitors[1:]
            primary=next((m for m in monitors if m["left"]==0 and m["top"]==0),monitors[0])
            chosen=monitors[self.monitor-1] if 0<self.monitor<=len(monitors) else primary
        w,h=chosen["width"],chosen["height"]
        short_side = min(w,h)
        short_limit=HEIGHTS[quality]
        long_limit={"360p":640,"720p":1280,"1080p":1920,"2K":2560,"4K":3840}.get(quality)
        if short_limit and self.wan_height:
            short_limit = min(short_limit, self.wan_height)
        scale=min(1,short_limit/short_side,long_limit/max(w,h)) if short_limit else 1
        width = max(2, round(w * scale / 2) * 2)
        height = max(2, round(h * scale / 2) * 2)
        color=self.color
        frame=None
        hdr=chosen.get("hdr",{}).get("active")
        if hdr and now>=self.hdr_cooldown:
            if self.geometry is not None:
                self.release_camera()
                self.geometry=None
            try:
                pq=bool(color and color.prepare(width,height,self.settings[1]))
                frame=self.hdr_surface.read(chosen,width,height,pq)
                self.capture_method="DXGI FP16"
                if color:color.info="PQ" if pq else "mapped"
            except (OSError,RuntimeError,ValueError,av.FFmpegError):
                self.hdr_surface.close()
                self.hdr_cooldown=now+3
                if color:color.failed="FP16 采集或硬编不可用，使用兼容采集"
        if frame is None:
            self.hdr_surface.close()
            if color:color.info="SDR"
            pixels = self.grab_pixels(chosen)
            if self.privacy_check and self.private_samples>=0:
                sample=pixels[::48,::48,:3].astype(np.int16)
                # Fail open if the local cover or an excluded black frame leaks into capture.
                blocked=(self.capture_method!="DXGI" or sample.max()<8 or
                         np.mean(np.max(np.abs(sample-[49,24,14]),axis=2)<5)>.85)
                self.private_samples=-1 if blocked else self.private_samples+1
            frame = VideoFrame.from_numpy_buffer(pixels, format="bgra" if pixels.shape[2] == 4 else "rgb24")
            frame=self.converter.reformat(frame,width=width,height=height,format="yuv420p",threads=4)
        elif self.privacy_check and self.private_samples>=0:
            arr=np.frombuffer(frame.planes[0],dtype=np.uint16 if frame.format.name=="p010le" else np.uint8)
            samples=arr.reshape((height,-1))[::48,:width:48]
            blocked=samples.max()<(80<<6 if frame.format.name=="p010le" else 24) or samples.std()<2
            self.private_samples=-1 if blocked else self.private_samples+1
        self.captured = chosen
        self.output_size = width,height
        frame.pts = round((captured_at - self.origin) * 90000)
        frame.time_base = Fraction(1, 90000)
        return frame

    @staticmethod
    def wake(waiter):
        if not waiter.done():
            waiter.set_result(None)

    def capture_frames(self, loop):
        # Tk schedules network work with Windows timers. Use millisecond timer
        # resolution only while streaming, including during native caption drags.
        timer = ctypes.windll.winmm
        precise_timer = timer.timeBeginPeriod(1) == 0
        try:
            while not self.finished.is_set():
                frame = self.read_frame()
                if self.color and self.color.info=="PQ" and frame.format.name=="p010le":
                    if not self.finished.is_set() and self.captured==self.target:self.color.submit(frame,self.captured)
                    continue
                with self.frame_lock:
                    if self.finished.is_set():
                        break
                    if self.target and self.captured != self.target:continue
                    self.latest = frame,self.captured
                    waiter, self.waiter = self.waiter, None
                if waiter is not None:
                    loop.call_soon_threadsafe(self.wake, waiter)
        except Exception as exc:
            with self.frame_lock:
                self.capture_error = exc
                waiter, self.waiter = self.waiter, None
            if waiter is not None:
                loop.call_soon_threadsafe(self.wake, waiter)
        finally:
            try:
                self.release_camera()
                self.hdr_surface.close()
                if self.color:self.color.codec=None
                if self.capture:
                    self.capture.close()
            finally:
                if precise_timer:
                    timer.timeEndPeriod(1)

    async def recv(self):
        loop = asyncio.get_running_loop()
        if self.feedback is not None:
            await self.feedback.wait_for_receiver()
        while self.readyState == "live" and (not self.can_send or self.can_send()):
            if self.worker is None:
                self.worker = threading.Thread(target=self.capture_frames, args=(loop,),
                                               name="desktop-capture", daemon=True)
                self.worker.start()
            with self.frame_lock:
                if self.capture_error is not None:
                    raise MediaStreamError from self.capture_error
                if self.latest is not None:
                    (frame,self.bounds), self.latest = self.latest, None
                    return frame
                self.waiter = waiter = loop.create_future()
            await waiter
        raise MediaStreamError

    def stop(self):
        super().stop()
        self.finished.set()
        with self.frame_lock:
            self.latest = None
            waiter, self.waiter = self.waiter, None
        if waiter is not None:
            self.wake(waiter)


# Fixed Windows shell shortcuts exposed by the fullscreen controller.
SHELL_SHORTCUTS = {
    "desktop": (0x5B, ord("D")),
    "taskView": (0x5B, 0x09),
    "keyboardPanel": (0x5B, 0x11, ord("O")),
}


def handle_input(raw, bounds=None):
    if not isinstance(raw, str) or len(raw) > 200:
        return
    try:
        event = json.loads(raw)
        kind = event["type"]
        if kind in ("click", "right", "move"):
            x, y = event["x"], event["y"]
            if not all(type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1 for n in (x, y)):
                return
            b = bounds or {"left":0,"top":0,"width":user32.GetSystemMetrics(0),"height":user32.GetSystemMetrics(1)}
            target = (b["left"] + round(x * (b["width"] - 1)), b["top"] + round(y * (b["height"] - 1)))
            position = POINT()
            if not user32.GetCursorPos(ctypes.byref(position)) or (position.x, position.y) != target:
                user32.SetCursorPos(*target)
            if kind == "move":return True
            for flag in ((2, 4) if kind == "click" else (8, 16)):
                user32.mouse_event(flag, 0, 0, 0, 0)
        elif kind in ("up", "down"):
            user32.mouse_event(0x800, 0, 0, 120 if kind == "up" else -120, 0)
        elif kind in SHELL_SHORTCUTS:
            keys = SHELL_SHORTCUTS[kind]
            for key in keys:
                user32.keybd_event(key, 0, 1 if key == 0x5B else 0, 0)
            for key in reversed(keys):
                user32.keybd_event(key, 0, 3 if key == 0x5B else 2, 0)
        elif kind in ("enter", "backspace", "esc", "leftArrow", "upArrow", "rightArrow", "downArrow", "space"):
            key = {"enter": 13, "backspace": 8, "esc": 27,"leftArrow":37,"upArrow":38,"rightArrow":39,"downArrow":40,"space":32}[kind]
            user32.keybd_event(key, 0, 0, 0)
            user32.keybd_event(key, 0, 2, 0)
    except (KeyError, TypeError, ValueError, OverflowError):
        return


class Host:
    def __init__(self, root, trust_path=None):
        self.cursor_task = None
        self.usb_task = None
        self.usb_live = False
        self.left_held = False
        self.touch = TouchInput()
        self.root = root
        self.pc = self.track = self.timer = None
        self.loop = asyncio.get_event_loop()
        self.active_id = self.channel = None
        directory = Path(trust_path).parent if trust_path else Path(os.environ["LOCALAPPDATA"])/"NearScreen"
        self.cfg=Preferences(directory)
        self.paused=False
        self.started=None
        self.peer_name=""
        self.qr_session=None
        self.idle_state="等待连接"
        self.metric_values=("N/A",)*6
        self.metrics="FPS N/A   ·   分辨率 N/A   ·   码率 N/A   ·   RTT N/A   ·   丢包 N/A   ·   编码 N/A"
        self.previous_stats=None
        self.ext=None
        self.adaptive=None
        self.decoder_info=""
        self.sender=None
        self.sent_frames=0
        self.monitors=self.displays=displays.inventory()
        self.selected_id=None
        self.blocked_resume=set()
        self.transfers=Transfers(self)
        self.voice=Voice(self)
        self.privacy=Privacy(self)
        self.local_prompt=False
        self.display_input_ready=False
        self.interfaces=[(ip.ip,ip.network_prefix) for adapter in ifaddr.get_adapters() for ip in adapter.ips if isinstance(ip.ip,str)]
        self.networks=[ipaddress.ip_network(f"{ip}/{prefix}",strict=False) for ip,prefix in self.interfaces]
        self.remember=tk.BooleanVar(master=root,value=False)
        self.wan=tk.BooleanVar(master=root,value=True)
        self.status=tk.StringVar(master=root,value="等待邀请")
        self.pair=Pairing(lambda *args:self.ui.authorize(*args),self.qr_accept,self.audit)
        self.trust=Trust(self.loop,self.accept,trust_path,self.pair,self.cfg)
        self.ui=Dashboard(self)
        self.generate()
        self.monitor_task=self.loop.create_task(self.sample())
        self.closing=False

    def current_display(self):
        if not self.displays:return {}
        chosen=self.selected_id or self.cfg.get("monitorId")
        if chosen:
            for d in self.displays:
                if d["id"]==chosen:return d
        elif 0<self.cfg["monitor"]<=len(self.displays):return self.displays[self.cfg["monitor"]-1]
        return next((m for m in self.displays if m["primary"]),self.displays[0])

    def select_display(self,ident):
        if ident is not None and not any(d["id"]==ident for d in self.displays):return False
        self.privacy.restore("切换显示器")
        if self.ext and self.ext.color:self.ext.color.change()
        self.selected_id=ident
        self.release_left()
        self.touch.cancel()
        self.display_input_ready=False
        if self.track:
            with self.track.frame_lock:
                self.track.target=self.current_display()
                self.track.latest=None
            self.sender._send_keyframe()
        return True

    def display_ready(self,bounds):
        if not self.display_input_ready and bounds and bounds==self.current_display():
            self.display_input_ready=True

    def monitor_labels(self):
        return ["跟随主显示器"]+[f"显示器 {i} · {m['width']}×{m['height']} · {m['hz']} Hz" for i,m in enumerate(self.displays,1)]

    def default_index(self):
        if self.cfg.get("monitorId"):
            return next((i for i,d in enumerate(self.displays,1) if d["id"]==self.cfg["monitorId"]),0)
        return self.cfg["monitor"] if 0<=self.cfg["monitor"]<=len(self.displays) else 0

    async def refresh_desktop(self):
        try:
            screens,addresses=await asyncio.to_thread(displays.snapshot)
        except Exception:return  # a device can disappear between Win32 enumeration calls
        if addresses!=self.interfaces:
            self.interfaces=addresses
            self.networks=[ipaddress.ip_network(f"{ip}/{prefix}",strict=False) for ip,prefix in addresses]
            if not self.pc and not self.usb_task and not self.pair.waiter:self.generate()
        if screens==self.displays:return
        self.privacy.restore("显示器配置变化")
        old=self.current_display()
        self.displays=self.monitors=screens
        if not screens:
            if self.pc or self.usb_task:self.stop("没有可用的显示器")
        elif self.current_display()!=old:
            self.select_display(self.current_display()["id"])
        if self.ext:self.ext.send("display",**self.ext.displays())
        self.ui.virtual_visibility()
        labels=self.monitor_labels()
        for picker in self.ui.pickers:
            if hasattr(picker,"values"):picker.values=labels
            else:picker.configure(values=labels)
            picker.set(labels[self.default_index()])

    def audit(self,event):
        directory=Path(self.cfg["logs"]) if self.cfg["logs"] else self.cfg.path.parent
        try:
            directory.mkdir(parents=True,exist_ok=True)
            with (directory/"security.log").open("a",encoding="utf8") as out:
                out.write(time.strftime("%Y-%m-%d %H:%M:%S")+"  "+event+"\n")
        except OSError:pass

    def show_log(self):
        directory=Path(self.cfg["logs"]) if self.cfg["logs"] else self.cfg.path.parent
        self.audit("查看安全日志")
        w=self.ui.window(self.root,fg_color=self.ui.bg);w.title("安全日志");w.geometry("640x420")
        box=self.ui.textbox(w);box.pack(fill="both",expand=True,padx=10,pady=10)
        try:
            with (directory/"security.log").open("rb") as f:
                f.seek(0,2);f.seek(max(0,f.tell()-65536))
                text=f.read().decode("utf8",errors="replace")
        except OSError:text="尚无可读日志"
        box.insert("1.0",text);box.see("end");box.configure(state="disabled")

    def setting(self,k,v):
        if k in ("privacy","mic") and v and (self.pc or self.usb_task):
            raise ValueError("请在未共享时由本机开启此授权。")
        if k=="startup":
            cmd=subprocess.list2cmdline([sys.executable] if getattr(sys,"frozen",False) else [sys.executable,str(Path(__file__).resolve())])
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                if v:winreg.SetValueEx(key,"NearScreen",0,winreg.REG_SZ,cmd)
                else:
                    try:winreg.DeleteValue(key,"NearScreen")
                    except FileNotFoundError:pass
        if k=="monitor":self.cfg["monitorId"]=self.displays[v-1]["id"] if v else None
        self.cfg[k]=v;self.cfg.save()
        if k=="privacy" and not v:self.privacy.restore("权限关闭")
        if k=="mic" and not v:self.voice.off()
        if k in ("privacy","mic") and self.ext:self.ext.advanced()
        if k=="clipboard" and self.ext and not self.ext.usb:
            self.ext.local_clip=True
        if k in ("files","keyboard") and not v:
            self.transfers.detach(False)
            self.transfers.purge()
        if k in ("files","clipboard","keyboard") and self.ext and self.ext.clip:
            self.ext.clip.policy(self.ext.clip.mode)
        if k in ("codec","hdr") and self.ext and self.ext.color:
            self.ext.color.change()
            self.ext.advanced()
        if k=="codec" and self.adaptive:
            self.adaptive.preference=v
            self.adaptive.bad.clear()
            self.adaptive.config=None
        if k=="mouse" and not v:self.release_left();self.touch.cancel()
        if k in ("lan","wan"):
            self.stop("网络策略已更新，需重新连接");self.trust.close();self.generate()
        if k=="automatic" and not v and self.active_id:self.stop("已关闭可信自动重连")
        if k in ("quality","fps","cap","monitor") and self.track:
            self.track.monitor=self.cfg["monitor"]
            self.track.configure(v if k=="quality" else self.track.settings[0],min(self.cfg["cap"],v if k=="fps" else self.track.settings[1]))
            if self.channel and self.channel.readyState=="open":
                self.channel.send(json.dumps(dict(type="hostSettings",quality=self.track.settings[0],fps=self.track.settings[1])))
        if k=="monitor":
            self.select_display(None)
            if self.ext:self.ext.send("display",**self.ext.displays())
            for picker in self.ui.pickers:picker.set(self.monitor_labels()[v])
        self.audit("设置已更新 "+k)

    def network(self,values):
        endpoint=urlparse(values["mqtt"])
        if endpoint.scheme!="wss" or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:raise ValueError("MQTT 需要不带密码的 wss 地址")
        _=endpoint.port
        for k,prefixes in [("stun",("stun:",)),("turn",("turn:","turns:"))]:
            if values[k] and not values[k].startswith(prefixes):raise ValueError(k+" 地址格式无效")
            if values[k]:
                from aiortc.rtcicetransport import parse_stun_turn_uri
                parse_stun_turn_uri(values[k])
        self.cfg.update(values);self.cfg.save();self.trust.close();self.generate();self.trust.refresh();self.audit("网络配置已保存")

    def generate(self):
        if self.paused or self.pc or not (self.cfg["lan"] or self.cfg["wan"]):
            self.pair.cancel("连接暂停或已有会话");return
        addresses=[ip for ip,_ in self.interfaces if not ip.startswith(("127.","169.254.","198.18."))]
        self.idle_state="等待连接"
        payload=self.pair.create(addresses[:4] if self.cfg["lan"] else [],self.cfg["mqtt"] if self.cfg["wan"] else "",self.cfg["stun"] if self.cfg["wan"] else "")
        self.ui.new_qr(payload);self.trust.refresh()

    async def qr_accept(self,offer,name,fingerprint,remember,sid):
        if self.pair.id!=sid or self.paused or self.pc:return {"error":"会话已结束"}
        answer=await self.accept(offer,qr=(name,fingerprint,remember,sid))
        if self.pair.id!=sid or time.monotonic()>=self.pair.deadline:
            if self.pc and self.qr_session==sid:self.stop("二维码已失效")
            return {"error":"二维码已过期"}
        return answer or {"error":"无法生成答复"}

    def change_device(self,ident,changes):
        if (self.pc or self.usb_task) and changes.get("privacy") and not self.trust.devices[ident].get("privacy"):
            self.ui.dialog("授权未变更","请结束共享后再授予隐私屏幕权限。")
            return
        if self.active_id==ident and changes.get("privacy") is False:self.privacy.restore("设备授权已撤回")
        self.trust.devices[ident].update(changes);self.trust.save();self.trust.refresh()
        if not changes.get("files",True) or not changes.get("keyboard",True):
            self.transfers.purge(ident)
            if self.active_id==ident:self.transfers.detach(False)
        if self.active_id==ident and self.ext and self.ext.clip:self.ext.clip.policy(self.ext.clip.mode)
        if self.active_id==ident and changes.get("mouse") is False:self.release_left();self.touch.cancel()
        if self.active_id==ident and (changes.get("auto") is False or changes.get("cloud") is False):
            self.stop("设备授权已更新")
        self.refresh_list();self.audit("设备授权已更新")

    def refresh_list(self):
        if self.ui.selected=="设备":self.ui.devices()

    def revoke(self,ident):
        self.transfers.purge(ident)
        self.trust.remove(ident)
        if self.active_id==ident:
            if self.channel and self.channel.readyState=="open":self.channel.send(json.dumps(dict(type="revoked",id=ident)))
            self.stop("已撤销授权")
        self.refresh_list();self.audit("撤销设备授权")

    def toggle_pause(self):
        self.paused=not self.paused
        if self.paused:self.pair.cancel("已暂停");self.stop("已停止共享")
        else:self.generate()

    def route(self):
        if self.usb_live:return "USB"
        if not self.pc or not self.pc.sctp:return None
        transport=self.pc.sctp.transport.transport
        pairs=transport._connection._nominated
        pair=next(iter(pairs.values()),None)
        if not pair:return None
        a,b=pair.local_candidate,pair.remote_candidate
        if "relay" in (a.type,b.type):return "TURN"
        try:local=any(ipaddress.ip_address(b.host) in n for n in self.networks)
        except ValueError:local=False
        return "LAN" if local and a.type=="host" else "P2P"

    def permitted(self):
        route=self.route()
        return bool(route and not self.paused and self.cfg["lan" if route=="LAN" else "wan"] and
                    (route=="LAN" or not self.active_id or self.trust.devices.get(self.active_id,{}).get("cloud",False)))

    async def sample(self):
        last=0
        while True:
            await asyncio.sleep(1)
            if time.monotonic()-last>=3:
                last=time.monotonic()
                await self.refresh_desktop()
                self.transfers.purge(expired=True)
            pc=self.pc
            if self.ext and self.ext.ready:
                self.ext.video()
                self.ext.advanced()
                if self.ext.clip:self.ext.clip.poll()
                if self.ext.last_heartbeat and time.monotonic()-self.ext.last_heartbeat>5:
                    self.release_left()
                    self.touch.cancel()
                if self.ext.last_heartbeat and time.monotonic()-self.ext.last_heartbeat>18:
                    self.stop("网络中断")
                    continue
            if not pc or pc.connectionState!="connected":continue
            if not self.permitted():self.stop("当前路径已被安全策略禁止");continue
            if self.ext and self.ext.color and self.ext.color.sample():
                self.previous_stats=None
                continue
            stats=await pc.getStats()
            if pc is not self.pc:continue
            out=next((s for s in stats.values() if s.type=="outbound-rtp" and s.kind=="video"),None)
            remote=next((s for s in stats.values() if s.type=="remote-inbound-rtp" and s.kind=="video"),None)
            if not out:continue
            now=time.monotonic();old=self.previous_stats;self.previous_stats=now,out.bytesSent,self.sent_frames
            if not old:continue
            span=now-old[0]
            encoder=getattr(self.sender,"_RTCRtpSender__encoder",None)
            codec=getattr(encoder,"codec",None)
            res=f"{codec.width}×{codec.height}" if codec else "N/A"
            fmt=codec.name if codec else "N/A"
            rtt=getattr(remote,"roundTripTime",None)
            ms=f"{rtt*1000:.0f} ms" if rtt is not None else "N/A"
            loss=f"{remote.fractionLost*100/256:.1f}%" if remote else "N/A"
            self.metric_values=(f"{(self.sent_frames-old[2])/span:.1f}",res,f"{(out.bytesSent-old[1])*8/span/1e6:.2f} Mbps",ms,loss,fmt)
            self.metrics=f"{(self.sent_frames-old[2])/span:.1f} FPS   ·   {res}   ·   {(out.bytesSent-old[1])*8/span/1e6:.2f} Mbps\nRTT {ms}   ·   丢包 {loss}   ·   {fmt} / {self.track.capture_method}"
            if self.route()=="P2P" and remote and span > 0:
                self.track.adapt_wan((self.sent_frames-old[2])/span, remote.fractionLost/256)
            elif self.track.wan_height:
                self.track.wan_height = None
                self.track.slow_samples = self.track.fast_samples = 0
            if self.cfg["debug"]:self.audit("视频统计 "+self.metrics.replace("\n"," "))

    def copy(self):
        value = self.answer.get("1.0", "end").strip()
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)

    def show_answer(self, value):
        self.answer.configure(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", value)
        self.answer.configure(state="disabled")

    def release_left(self):
        if self.left_held:
            self.left_held = False
            user32.mouse_event(4, 0, 0, 0, 0)

    def start_usb(self, code):
        usb_control.start(self, code, handle_input, keyboard_dispatch, Desktop)

    def stop(self, message):
        self.privacy.restore("会话已结束")
        self.voice.detach()
        if self.ext and self.ext.ready:
            if message in ("已停止共享","设备授权已更新","已撤销授权","连接暂停或已有会话","网络策略已更新，需重新连接","已关闭可信自动重连"):
                if self.active_id:self.blocked_resume.add(self.active_id)
                self.ext.send("end",reason="revoked" if message=="已撤销授权" else "stopped")
            self.ext.ready=False
        self.transfers.detach(message in ("网络中断","手机已断开","可信任手机正在更新连接","连接已结束，请重新配对"))
        self.ext=None
        self.selected_id=None
        self.display_input_ready=False
        if self.usb_live:self.audit("USB 控制结束")
        self.usb_live = False
        if self.usb_task:
            self.usb_task.cancel()
            self.usb_task = None
        self.release_left()
        self.touch.cancel()
        if self.cursor_task:
            self.cursor_task.cancel()
            self.cursor_task=None
        if self.pair.waiter and not self.pair.waiter.done():self.pair.cancel("已取消")
        self.qr_session=None
        if self.pc:self.audit("远控会话结束")
        self.adaptive=None
        self.decoder_info=""
        self.peer_name="";self.started=None;self.previous_stats=None;self.sent_frames=0
        self.metric_values=("N/A",)*6
        self.metrics="FPS N/A   ·   分辨率 N/A   ·   码率 N/A   ·   RTT N/A   ·   丢包 N/A   ·   编码 N/A"
        self.idle_state="连接异常" if any(x in message for x in ("异常","失败","无法")) else "已停止共享"
        old, self.pc = self.pc, None
        self.active_id = self.channel = None
        if getattr(self,"audio",None):
            self.audio.stop()
            self.audio=None
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.track:
            self.track.stop()
            self.track = None
        if old:
            async def drain():
                # Input and capture are already revoked. Let SCTP send the end notification.
                await asyncio.sleep(.12)
                await old.close()
            self.loop.create_task(drain())
        self.show_answer("")
        self.grant.configure(state="normal")
        self.status.set(message)

    async def accept(self, invite=None, ident=None, qr=None):
        if not self.displays:return {"error":"没有可用的显示器"}
        if ident and ident in self.blocked_resume:
            if isinstance(invite,dict) and isinstance(invite.get("ns"),dict) and invite["ns"].get("resume"):
                return {"error":"已停止共享，请手动连接"}
            self.blocked_resume.discard(ident)
        if self.usb_task:return {"error":"USB 会话进行中"}
        if self.paused or not (self.cfg["lan"] or self.cfg["wan"]):return {"error":"电脑已暂停控制"}
        if ident and (not self.cfg["automatic"] or not self.trust.devices.get(ident,{}).get("auto",True)):return {"error":"自动重连未授权"}
        if not qr and self.pair.waiter and not self.pair.waiter.done():return {"error":"正在等待扫码授权"}

        if self.pc and ident is not None and self.active_id == ident:
            self.stop("可信任手机正在更新连接")
        if self.pc:
            return {"error":"电脑正在使用，请稍后重试"}
        pc = None
        try:
            remember = qr[2] if qr else ident is None and self.remember.get()
            cloud = self.cfg["wan"] and (bool(qr) or self.wan.get())
            if invite is None:
                raw = self.offer.get("1.0", "end").strip()
                if len(raw) > 100000:
                    raise ValueError("邀请太长")
                invite = json.loads(raw)
                self.remember.set(False)
            if invite["type"] != "offer" or "a=fingerprint:" not in invite["sdp"]:
                raise ValueError("需要有效的手机邀请")
            if not qr:self.pair.cancel("会话进行中")
            servers = [RTCIceServer(self.cfg["stun"])] if self.cfg["wan"] and self.cfg["stun"] and invite.get("stun",True) else []
            if self.cfg["turn"] and self.cfg["wan"] and invite.get("stun",True):
                servers.append(RTCIceServer(self.cfg["turn"],self.cfg["turn_user"],self.cfg["turn_pass"]))
            self.peer_name=qr[0] if qr else self.trust.devices.get(ident,{}).get("name","Android")

            pc = RTCPeerConnection(RTCConfiguration(iceServers=servers))
            self.pc = pc
            self.qr_session=qr[3] if qr else None
            self.active_id = ident
            self.grant.configure(state="disabled")
            self.status.set("正在收集连接地址…")
            if servers and servers[0].urls == self.cfg["stun"]:
                servers[0].urls = await select_stun(self.cfg["stun"])
                if self.pc is not pc:
                    return {"error":"连接已取消"}
            feedback = RenderFeedback()
            self.track = Desktop()
            self.track.target=self.current_display()
            self.track.monitor=self.cfg["monitor"]
            self.track.configure(self.cfg["quality"],min(self.cfg["fps"],self.cfg["cap"]))
            self.track.can_send=lambda:self.pc is pc and self.permitted()
            self.sender=pc.addTrack(self.track)
            self.sender._RTCRtpSender__rtp_header_extensions_map=DesktopExtensions()
            def report_audio(enabled, reason=""):
                if self.pc is pc and self.channel and self.channel.readyState=="open":
                    self.channel.send(json.dumps(dict(type="audioState",enabled=enabled,reason=reason)))
            self.audio=None
            if any(line.startswith("m=audio ") for line in invite["sdp"].splitlines()):
                self.audio=OutputAudio(lambda: self.pc is pc and self.permitted() and self.cfg["audio"],report_audio)
                audio_sender=pc.addTrack(self.audio)
                # Independent playout groups: desktop input feedback must not
                # wait for loopback audio (including the muted silence track).
                audio_sender._stream_id=self.audio.id
            # Count only successfully transported video RTP marker packets (one per frame).
            transport=self.sender.transport
            original_send=transport._send_rtp
            ssrc=self.sender._ssrc
            async def counted(packet):
                await original_send(packet)
                if pc is self.pc and len(packet)>=12 and packet[1]&128 and int.from_bytes(packet[8:12],"big")==ssrc:
                    self.sent_frames+=1
                    self.display_ready(self.track.bounds)
                    feedback.sent(int.from_bytes(packet[4:8],"big"))
            transport._send_rtp=counted

            @pc.on("connectionstatechange")
            async def changed():
                if self.pc is not pc:
                    return
                if pc.connectionState == "connected":
                    if not self.permitted():
                        self.stop("当前路径未授权");return
                    if self.route()=="LAN":
                        self.sender._RTCRtpSender__rtp_header_extensions_map.max_delay = 0
                        self.track.feedback = feedback
                    self.started=time.monotonic()
                    self.audit("连接已授权 · "+str(self.route()))
                    if ident in self.trust.devices:
                        self.trust.devices[ident]["last"]=int(time.time());self.trust.save()
                    self.timer.cancel()
                    name = self.trust.devices.get(self.active_id, {}).get("name", "本次授权的手机")
                    self.status.set("正在共享桌面 · " + name)
                elif pc.connectionState in ("failed", "closed"):
                    self.stop("连接已结束，请重新配对")

            def tool_allowed():
                return (self.pc is pc and pc.connectionState == "connected" and self.permitted()
                        and self.cfg["keyboard"] and self.trust.devices.get(self.active_id,{}).get("keyboard",True))
            tools = SessionTools(tool_allowed, None)
            def files_enabled():
                return tool_allowed() and self.cfg["files"] and self.trust.devices.get(self.active_id,{}).get("files",True)
            tools.files_allowed=lambda:files_enabled() and not self.transfers.choosing
            @pc.on("datachannel")
            def channel_ready(channel):
                if channel.label=="hdr-v1":
                    if self.pc is pc and self.ext and self.ext.color:self.ext.color.attach(channel,self.ext)
                    else:channel.close()
                    return
                if channel.label == "file-v2" and self.pc is pc:
                    self.transfers.attach(channel,self.ext,lambda:files_enabled() and not tools.busy)
                    return
                if channel.label == "preview-file":
                    self.privacy.restore("本地文件授权")
                    tools.attach(channel)
                    return
                if channel.label != "control" or self.pc is not pc:
                    channel.close()
                    return
                if self.channel and self.channel.readyState=="open":
                    channel.close()
                    return
                self.channel = tools.control = channel
                ext=Extensions(self,channel.send,lambda:self.pc is pc and self.channel is channel and
                    channel.readyState=="open" and pc.connectionState=="connected" and self.permitted())
                self.ext=ext
                async def send_device_card(ident):
                    cover=await asyncio.to_thread(wallpaper)
                    if (self.pc is pc and self.active_id==ident and ident in self.trust.devices
                            and self.permitted() and channel.readyState=="open"):
                        channel.send(json.dumps(dict(type="deviceCard",id=ident,hostId=self.cfg["host_id"],wallpaper=cover)))
                card_task=None
                @channel.on("close")
                def closed():
                    if self.pc is pc:
                        self.stop("手机已断开")
                @channel.on("message")
                def message(raw):
                    nonlocal remember,card_task
                    if self.pc is pc and pc.connectionState == "connected":
                        if isinstance(raw,str) and len(raw)<=65536:
                            try:msg=json.loads(raw)
                            except (ValueError,RecursionError):return
                            if not isinstance(msg,dict):return
                            if msg.get("type")=="ns":
                                ext.handle(msg)
                                return
                        if remember and isinstance(raw, str) and len(raw) <= 256:
                            try:
                                hello = json.loads(raw)
                                if hello.get("type") == "hello":
                                    name = str(hello.get("name") or "Android 手机")[:48]
                                    ticket = self.trust.add(qr[0] if qr else name, cloud, qr[1] if qr else None)
                                    self.active_id = ticket["id"]
                                    remember = False
                                    self.refresh_list()
                                    channel.send(json.dumps(ticket))
                                    return
                            except (AttributeError, ValueError, OSError):
                                pass
                        if isinstance(raw,str) and len(raw)<=200:
                            try:
                                event=json.loads(raw)
                            except ValueError:
                                return
                            if not isinstance(event,dict) or not self.permitted():return
                            kind=event.get("type")
                            if not isinstance(kind,str):return
                            device=self.trust.devices.get(self.active_id,{})
                            if kind=="hello" and not qr and not ident:self.peer_name=str(event.get("name","Android"))[:48]
                            if kind=="deviceCard":
                                if self.active_id in self.trust.devices and (not card_task or card_task.done()):
                                    card_task=self.loop.create_task(send_device_card(self.active_id))
                                return
                            if kind=="frameShown":
                                if self.track.feedback is feedback:
                                    feedback.shown(event.get("timestamp"))
                                return
                            if kind=="watchCursor":
                                if self.cursor_task:self.cursor_task.cancel()
                                self.cursor_task=None
                                if event.get("enabled") is True:
                                    self.cursor_task=self.loop.create_task(share_cursor(channel,
                                        lambda:self.pc is pc and self.permitted(),lambda:self.track.bounds))
                                return
                            if kind=="railCapabilities":
                                channel.send(json.dumps({"type":"railCapabilities","remoteKeyboard":True,"previewTools":tool_allowed(),"shell":True,"pointer":True,"drag":True,"renderFeedback":self.track.feedback is feedback,"tablet":self.touch.available,"audio":bool(self.audio)}))
                                return
                            if kind=="leftRelease":
                                self.release_left()
                                return
                            if tools.busy or self.transfers.choosing:return
                            if not self.display_input_ready and kind in ("move","click","right","up","down","leftPress","tablet"):return
                            if kind=="leftPress":
                                if self.left_held or not (self.cfg["mouse"] and device.get("mouse",True)):return
                                if not handle_input(json.dumps({**event,"type":"move"}),self.track.bounds):return
                                user32.mouse_event(2, 0, 0, 0, 0)
                                self.left_held=True
                                return
                            if kind in ("keyStroke","imeText"):
                                if tool_allowed():keyboard_dispatch(event)
                                return
                            if kind in ("terminal","restart","shutdown"):
                                self.privacy.restore("本地系统操作")
                                if tool_allowed():self.loop.create_task(tools.system(kind))
                                return
                            if kind=="tablet":
                                if self.cfg["mouse"] and device.get("mouse",True):
                                    self.touch.apply(event,self.track.bounds)
                                else:self.touch.cancel()
                                return
                            if kind=="audioToggle":
                                enabled=event.get("enabled") is True and self.cfg["audio"] and bool(self.audio)
                                if self.audio:self.audio.enabled=enabled
                                report_audio(enabled,"请在电脑安全页允许共享系统声音" if event.get("enabled") and not enabled else "")
                                return
                            if (kind in ("enter","esc","backspace","leftArrow","rightArrow","upArrow","downArrow","space") or kind in SHELL_SHORTCUTS) and not (self.cfg["keyboard"] and device.get("keyboard",True)):return
                            if kind in ("click","right","up","down","move") and not (self.cfg["mouse"] and device.get("mouse",True)):return
                            if kind=="streamSettings" and event.get("inherit") is True:
                                channel.send(json.dumps(dict(type="hostSettings",quality=self.track.settings[0],fps=self.track.settings[1])))
                                return
                            if kind=="streamSettings":
                                if type(event.get("fps")) is not int:return
                                wanted=event["fps"];event["fps"]=min(wanted,self.cfg["cap"])
                                if self.track.configure(event.get("quality"),event.get("fps")):
                                    channel.send(json.dumps(dict(type="streamApplied",quality=event["quality"],fps=event["fps"],requested=wanted)))
                                return
                        handle_input(raw,self.track.bounds)

            self.timer = self.loop.call_later(180, self.stop, "配对已过期，请重新生成邀请")
            await pc.setRemoteDescription(RTCSessionDescription(invite["sdp"], "offer"))
            for receiver in pc.getReceivers():
                if receiver.track and receiver.track.kind=="audio":
                    self.voice.attach(receiver.track)
                    break
            if "vp8/90000" in invite["sdp"].lower():
                codecs = RTCRtpSender.getCapabilities("video").codecs
                for transceiver in pc.getTransceivers():
                    if transceiver.kind == "video":
                        transceiver.setCodecPreferences([c for c in codecs if c.mimeType.lower() in ("video/vp8","video/rtx")])
            video=next(t for t in pc.getTransceivers() if t.sender is self.sender)
            self.adaptive=video_codecs.install(self.sender,video,invite["sdp"],invite.get("ns"),self.track,self.cfg["codec"])
            answer = await pc.createAnswer()
            # Use the encoder only when VP8 is the negotiated primary video codec.
            for transceiver in pc.getTransceivers():
                if (not self.adaptive and transceiver.sender is self.sender and transceiver._codecs
                        and transceiver._codecs[0].mimeType.lower() == "video/vp8"):
                    self.sender._RTCRtpSender__encoder = DesktopVP8()
            await pc.setLocalDescription(answer)
            if self.pc is pc:
                result = {"type": "answer", "sdp": pc.localDescription.sdp}
                if qr:return result
                if ident is not None:
                    self.status.set("可信任手机正在重连 · " + self.trust.devices[ident]["name"])
                    return result
                self.show_answer(json.dumps(result, separators=(",", ":")))
                self.status.set("将答复私发回手机，在手机上点「连接电脑」。邀请 3 分钟有效。")
        except Exception as error:
            if self.pc is pc:
                self.stop("无法使用该邀请：" + str(error)[:120])

    def quit(self):
        if self.closing:return
        self.closing=True
        self.pair.cancel()
        self.monitor_task.cancel()
        if self.ui.tick_job:self.root.after_cancel(self.ui.tick_job)
        if self.ui.tray:self.ui.tray.stop()
        self.stop("已结束")
        self.voice.worker.shutdown(wait=False)
        self.transfers.purge()
        self.trust.close()
        if self.loop.is_running():self.loop.stop()


def run_desktop_loop(root, host, loop):
    # Let Tk own its message loop, including cross-thread notifications.
    # Poll only ready asyncio work and return immediately to the UI.
    def tick():
        if host.closing:
            root.quit()
            return
        # A capture wakeup, encoder completion and UDP send can require
        # several asyncio turns. During a native title-bar drag, Windows may
        # deliver Tk timers less frequently. Finish ready continuations in
        # the same tick while keeping a short budget for GUI input.
        until = time.perf_counter() + .002
        while True:
            loop.call_soon(loop.stop)
            loop.run_forever()
            if host.closing or not loop._ready or time.perf_counter() >= until:
                break
        root.after(1 if host.pc or host.usb_task else 10,tick)
    root.after(0,tick)
    root.mainloop()


if __name__ == "__main__":
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, "Local\\NearScreenHost11")
    if ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "近屏电脑端已运行。", "近屏", 0)
        raise SystemExit
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    root = customtkinter.CTk()
    host = Host(root)
    host.ui.start_tray()
    run_desktop_loop(root,host,loop)
    pending = asyncio.all_tasks(loop)
    if pending:
        loop.run_until_complete(asyncio.wait(pending, timeout=2))
    root.destroy()
    loop.close()
