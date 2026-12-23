"""Clipboard adapter and per-peer text synchronization. Never persist the text."""
import ctypes
import hashlib
import re
import secrets
import time
from collections import deque
import win32clipboard as clip
import pywintypes

LIMIT = 8192
DIRECTIONS = ("off", "send", "receive", "both")


def sequence():
    return ctypes.windll.user32.GetClipboardSequenceNumber()


def read():
    try:
        clip.OpenClipboard()
        try:
            if not clip.IsClipboardFormatAvailable(clip.CF_UNICODETEXT):return
            for name in ("ExcludeClipboardContentFromMonitorProcessing","Clipboard Viewer Ignore"):
                if clip.IsClipboardFormatAvailable(clip.RegisterClipboardFormat(name)):return
            value = clip.GetClipboardData(clip.CF_UNICODETEXT)
            if isinstance(value,str) and 0<len(value)<=LIMIT:return value
        finally:
            clip.CloseClipboard()
    except (OSError,pywintypes.error,TypeError):
        return


def write(text):
    try:
        clip.OpenClipboard()
        try:
            clip.EmptyClipboard()
            clip.SetClipboardText(text,clip.CF_UNICODETEXT)
        finally:
            clip.CloseClipboard()
        return True
    except (OSError,pywintypes.error,TypeError):
        return False


class Sync:
    def __init__(self, ext):
        self.ext=ext
        self.ids=deque(maxlen=64)
        self.last_digest=None
        self.last_write=0
        self.outgoing=self.incoming=False
        self.mode="off"
        self.seen=sequence()

    def policy(self,mode):
        if mode not in DIRECTIONS:return
        self.mode=mode
        host=self.ext.clipboard_mode()
        self.outgoing=host in ("both","send") and mode in ("both","receive")
        self.incoming=host in ("both","receive") and mode in ("both","send")
        self.seen=sequence()
        self.ext.send("policy",clipboard=host,send=self.incoming,receive=self.outgoing,
                      files=self.ext.files_allowed())

    def poll(self):
        if not self.outgoing or self.seen==sequence() or not self.ext.allowed():return
        self.seen=sequence()
        text=read()
        if not text:return
        data=text.encode("utf-8","replace")
        digest=hashlib.sha256(data).digest()
        if digest==self.last_digest or len(data)>LIMIT:return
        self.last_digest=digest
        self.ext.send("clip",id=secrets.token_hex(12),source="host",mime="text/plain",
                      size=len(data),text=data.decode())

    def receive(self,msg):
        ident,text=msg.get("id"),msg.get("text")
        if not isinstance(ident,str) or not re.fullmatch("[0-9a-f]{24}",ident):return
        status="INVALID"
        if not self.incoming:status="DENIED"
        elif ident in self.ids:status="DUPLICATE"
        elif time.monotonic()-self.last_write<.35:status="BUSY"
        elif (msg.get("mime")=="text/plain" and msg.get("source")=="controller"
              and isinstance(text,str) and "\0" not in text and 0<len(text)<=LIMIT):
            data=text.encode("utf-8","replace")
            if len(data)==msg.get("size") and len(data)<=LIMIT:
                self.last_write=time.monotonic()
                digest=hashlib.sha256(data).digest()
                if digest==self.last_digest:status="DUPLICATE"
                elif write(data.decode()):
                    self.ids.append(ident)
                    self.last_digest=digest
                    self.seen=sequence()
                    status="OK"
                else:status="BUSY"
        self.ext.send("clipAck",id=ident,status=status)
