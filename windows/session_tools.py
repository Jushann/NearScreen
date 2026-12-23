"""Interactive tools for an already authorized desktop session."""
import asyncio
import ctypes
import json
import os
from pathlib import Path
import subprocess
import tempfile

import win32ui

LIMIT = 8 * 1024 * 1024
CHUNK = 16384


def pick_path(receive, suggested):
    flags = 0x800 | 0x8 | (0x2 if receive else 0x1000)
    dialog = win32ui.CreateFileDialog(not receive, None, suggested if receive else None,
                                      flags, "所有文件 (*.*)|*.*||")
    dialog.SetOFNTitle("NearScreen · 保存手机发来的文件" if receive else "NearScreen · 选择发送到手机的文件")
    return Path(dialog.GetPathName()) if dialog.DoModal() == 1 else None


class SessionTools:
    def __init__(self, allowed, control):
        self.allowed = allowed
        self.files_allowed = allowed
        self.control = control
        self.busy = False
        self.file = None

    async def system(self, action):
        if self.busy or not self.allowed():
            return
        self.busy = True
        try:
            base = Path(os.environ["SystemRoot"]) / "System32"
            if action == "terminal":
                subprocess.Popen([str(base / "cmd.exe"), "/D"], creationflags=subprocess.CREATE_NEW_CONSOLE)
            else:
                label = {"restart": "重启", "shutdown": "关机"}[action]
                answer = await asyncio.to_thread(ctypes.windll.user32.MessageBoxW, 0,
                    "允许当前手机请求" + label + "这台电脑？", "NearScreen", 0x104 | 0x10000)
                if answer != 6 or not self.allowed():
                    return
                subprocess.Popen([str(base / "shutdown.exe"), "/r" if action == "restart" else "/s", "/t", "0"],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError:
            if self.allowed():
                self.control.send(json.dumps({"type":"toolError","message":"Windows 无法执行该操作"}))
        finally:
            self.busy = False

    def attach(self, ch):
        if self.busy or self.file or not self.files_allowed():
            ch.close()
            return
        self.file = ch
        queue = asyncio.Queue(maxsize=2)

        @ch.on("message")
        def message(data):
            if queue.full() or len(data) > CHUNK or not self.files_allowed():
                ch.close()
            else:
                queue.put_nowait(data)

        async def transfer():
            try:
                async def read():
                    value = await asyncio.wait_for(queue.get(), 90)
                    if not self.files_allowed():
                        raise ValueError()
                    return value
                meta = json.loads(await read())
                receive = meta["direction"] == "upload"
                if meta["direction"] not in ("upload","download"):
                    raise ValueError()
                size = meta.get("size",0)
                if type(size) is not int or not 0 <= size <= LIMIT:
                    raise ValueError()
                candidate = meta.get("name","")
                suggested = "NearScreen-file"
                if isinstance(candidate,str) and 0 < len(candidate) <= 180:
                    if not any(c in '<>:"/\\|?*' or ord(c)<32 for c in candidate) and not Path(candidate).is_reserved() and candidate==candidate.rstrip(". "):
                        suggested = candidate
                self.busy = True
                try:
                    path = await asyncio.to_thread(pick_path, receive, suggested)
                finally:
                    self.busy = False
                if not path or not self.files_allowed() or ch.readyState != "open":
                    return
                if receive:
                    data = bytearray()
                    ch.send("ready")
                    while len(data) < size:
                        block = await read()
                        if not isinstance(block,bytes) or not block or len(block)+len(data)>size:
                            raise ValueError()
                        data.extend(block)
                        ch.send("ack")
                    if await read() != "finish":
                        raise ValueError()
                    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                        name = Path(tmp.name)
                        try:
                            tmp.write(data)
                            tmp.close()
                            os.replace(name,path)
                        finally:
                            name.unlink(missing_ok=True)
                    ch.send("done")
                else:
                    with path.open("rb") as stream:
                        size=os.fstat(stream.fileno()).st_size
                        if size>LIMIT:raise ValueError()
                        ch.send(json.dumps({"size":size,"name":path.name}))
                        left=size
                        while left:
                            if await read()!="next":raise ValueError()
                            block=stream.read(min(CHUNK,left))
                            if not block:raise ValueError()
                            ch.send(block)
                            left-=len(block)
                        if await read()!="next":raise ValueError()
                        ch.send("done")
                await read()  # receiver closes after processing the completion message
            except (OSError, ValueError, TypeError, KeyError, asyncio.TimeoutError, RuntimeError, win32ui.error):
                pass
            finally:
                ch.close()
                if self.file is ch:self.file=None

        task=asyncio.create_task(transfer())
        @ch.on("close")
        def closed():
            task.cancel()
            if self.file is ch:self.file=None
