"""Consent and watchdog for a local, capture-excluded privacy screen."""
import asyncio
import subprocess
import sys
import time
from pathlib import Path


def native(name):
    root=Path(sys._MEIPASS) if getattr(sys,"frozen",False) else Path(__file__).parent/"build"/"native"
    return root/name


class Privacy:
    def __init__(self,host):
        self.host=host
        self.guard=None
        self.pending=False
        self.reason=""
        self.task=None
        self.binary=native("PrivacyGuard.exe")

    def denial(self):
        h=self.host
        if sys.getwindowsversion().build<19041 or not self.binary.is_file():return "需要 Windows 10 2004 以上及完整组件"
        if not h.active_id or h.active_id not in h.trust.devices:return "仅限已授权的可信设备"
        if not h.cfg["privacy"]:return "电脑端未开启隐私屏授权"
        if not h.trust.devices[h.active_id].get("privacy",False):return "未单独授予此设备隐私屏权限"
        if h.transfers.choosing or getattr(h,"local_prompt",False):return "本机正在确认其他操作"
        if not h.ext or h.ext.usb or not h.ext.allowed() or not h.track:return "需要有效的网络会话"
        if not h.display_input_ready:return "等待屏幕画面"
        if h.track.capture_method not in ("DXGI","DXGI FP16"):return "当前采集后端无法保证排除隐私层"
        return ""

    def state(self):
        return dict(allowed=not self.denial(),active=self.guard is not None and not self.pending,
                    pending=self.pending,reason=self.denial() or self.reason,
                    display=self.host.current_display().get("id"))

    def request(self,ext,enable):
        if not enable:
            self.restore("手机请求恢复")
        elif not self.guard and not self.pending:
            self.reason=self.denial()
            if not self.reason:
                self.pending=True
                self.task=self.host.loop.create_task(self.run(ext))
        ext.advanced()

    async def run(self,ext):
        h=self.host
        process=None
        try:
            h.release_left()
            h.touch.cancel()
            process=await asyncio.to_thread(subprocess.Popen,[str(self.binary)],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
            if self.task is not asyncio.current_task() or not ext.allowed():return
            self.guard=process
            result=await asyncio.wait_for(asyncio.to_thread(process.stdout.read,2),2)
            if result!=b"OK":
                self.restore("紧急键已占用" if process.poll()==12 else "系统无法安全排除本地隐私层")
                return
            started=time.monotonic()
            h.track.privacy_check=True
            h.track.private_samples=0
            while self.guard is process:
                rc=process.poll()
                if rc is not None:
                    self.restore("本地已恢复显示")
                    if rc==2:h.stop("已停止共享")
                    return
                if (ext is not h.ext or self.denial() or
                        time.monotonic()-(ext.last_heartbeat or 0)>6):
                    self.restore("会话中断或授权已变更")
                    return
                if h.track.private_samples<0 or (self.pending and time.monotonic()-started>2):
                    self.restore("采集未通过可见性检查")
                    return
                if self.pending and h.track.private_samples>=3:
                    self.pending=False
                    h.audit("隐私屏幕已开启")
                    ext.advanced()
                process.stdin.write(b".")
                process.stdin.flush()
                await asyncio.sleep(.22)
        except (OSError,ValueError,TimeoutError):
            if self.task is asyncio.current_task():self.restore("隐私屏幕启动或运行失败")
        finally:
            if process:
                try:process.stdin.close()
                except OSError:pass
                try:await asyncio.to_thread(process.wait,1)
                except subprocess.TimeoutExpired:process.terminate()
                process.stdout.close()
            if self.task is asyncio.current_task():
                self.restore("已恢复本地显示")

    def restore(self,reason="本机恢复显示"):
        if self.host.track:self.host.track.privacy_check=False
        if not self.guard and not self.pending:return
        process,self.guard=self.guard,None
        self.pending=False
        self.reason=reason
        self.task=None
        if process:
            try:process.stdin.close()
            except OSError:pass
        self.host.audit("隐私屏幕结束 · "+reason)
        if self.host.ext:self.host.ext.advanced()

