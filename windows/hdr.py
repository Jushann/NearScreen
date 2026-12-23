"""scRGB desktop -> GPU tone map or PQ P010 -> verified hardware codec."""
import asyncio
import ctypes as c
import struct
import time
from functools import lru_cache
from threading import BoundedSemaphore

import av
from privacy import native
from video_codecs import select_backend,open_encoder,order


@lru_cache(maxsize=1)
def library():
    dll=c.CDLL(str(native("NearHdr.dll")))
    dll.ns_open.argtypes=[c.c_int]*5
    dll.ns_open.restype=c.c_void_p
    dll.ns_frame.argtypes=[c.c_void_p,c.c_uint,c.c_float,c.c_void_p,c.c_uint,c.c_void_p,c.c_uint,c.c_void_p]
    dll.ns_close.argtypes=[c.c_void_p]
    dll.ns_close.restype=None
    return dll


class Surface:
    def __init__(self):
        self.pointer=self.config=None

    def close(self):
        if self.pointer:
            library().ns_close(self.pointer)
            self.pointer=self.config=None

    def read(self,target,w,h,pq,test=None):
        config=(target["left"],target["top"],w,h,test is not None)
        if config!=self.config:
            self.close()
            self.pointer=library().ns_open(*config)
            if not self.pointer:raise OSError("FP16 desktop unavailable")
            self.config=config
        frame=av.VideoFrame(w,h,"p010le")
        y,uv=frame.planes
        if test is not None and (test.shape!=(h,w,4) or test.dtype.name!="float16" or not test.flags.c_contiguous):
            raise ValueError("expected contiguous scRGB half floats")
        if not library().ns_frame(self.pointer,pq,target["hdr"].get("white",80),
                y.buffer_ptr,y.line_size,uv.buffer_ptr,uv.line_size,
                test.ctypes.data if test is not None else None):
            self.close()
            raise OSError("FP16 capture lost")
        if not pq:frame=frame.reformat(format="yuv420p",threads=4)
        frame.color_primaries,frame.color_trc,frame.colorspace,frame.color_range=(9,16,9,1) if pq else (1,1,1,1)
        return frame


def select_ten(caps,preference,w,h,fps):
    if not isinstance(caps,dict) or preference=="h264":return
    for name in order(preference):
        if name not in ("hevc","av1"):continue
        modes=caps.get(name)
        if not isinstance(modes,list):continue
        limit=max((min(240,m[2]) for m in modes[:24] if isinstance(m,list) and len(m)==3
                   and all(type(n) is int for n in m) and m[0]>=w and m[1]>=h),default=0)
        if limit<30:continue
        rate=min(fps,limit)
        backend=select_backend(name,w,h,rate,True)
        if backend:return name,backend,rate


class ColorStream:
    """One capture producer, bounded work submitted to the authenticated SCTP channel."""
    def __init__(self,host):
        self.host=host
        self.channel=None
        self.usb=False
        self.bounds=None
        self.mode="auto"
        self.caps={}
        self.full=False
        self.failed=""
        self.info="SDR"
        self.encoder=""
        self.config=self.codec=None
        self.max_rate=240
        self.epoch=0
        self.sent=self.bytes=self.ack=0
        self.last_ack=0
        self.last_sample=None
        self.stamps={}
        self.capacity=BoundedSemaphore(2)
        self.need_key=True
        self.lag=None

    def state(self):
        screen=self.host.current_display().get("hdr",{})
        return dict(source=screen,policy=self.host.cfg["hdr"],mode=self.info,depth=10 if self.info=="PQ" else 8,
                    color="BT.2020 PQ" if self.info=="PQ" else "BT.709" if self.info=="mapped" else "SDR",
                    encoder=self.encoder,reason=self.failed,confirmed=self.ack>0 and self.info=="PQ",
                    transport="usb-hdr" if self.usb else "hdr-v1",ackMs=self.lag,capture=native("NearHdr.dll").is_file())

    def change(self,reason=""):
        self.epoch+=1
        self.failed=reason
        self.stamps.clear()
        self.sent=self.ack=self.bytes=0
        self.last_sample=None
        self.need_key=True
        self.lag=None
        self.max_rate=240
        self.encoder=""
        self.info="SDR"
        if not self.usb and self.host.sender:self.host.sender._send_keyframe()

    def handle(self,event):
        op=event.get("op")
        if op=="hdr":
            if event.get("mode") not in ("auto","on","sdr"):return
            self.mode=event["mode"]
            self.full=event.get("full") is True
            self.caps=event.get("pq",{})
            self.change()
        elif op=="hdrError":self.change("终端解码或输出失败，已切换色调映射")
        elif op=="hdrAck":
            n=event.get("frame")
            if event.get("epoch")==self.epoch and type(n) is int and self.ack<n<=self.sent:
                self.ack=n
                self.last_ack=time.monotonic()
                if n in self.stamps:self.lag=round((self.last_ack-self.stamps[n])*1000)
                self.stamps={k:v for k,v in self.stamps.items() if k>n}
                self.host.display_ready(self.bounds)

    def attach(self,ch,ext):
        if not ext or "hdr" not in ext.features or self.channel or not ch.ordered or ch.maxRetransmits is not None or ch.maxPacketLifeTime is not None:
            ch.close()
            return
        self.channel=ch
        @ch.on("close")
        def close():
            if self.channel is ch:
                self.channel=None
                self.change("HDR 通道关闭")
        @ch.on("message")
        def invalid(_):ch.close()

    def desired(self):
        return (self.full and self.channel and self.channel.readyState=="open" and not self.failed
                and self.mode!="sdr" and self.host.cfg["hdr"]!="sdr")

    def prepare(self,w,h,fps):
        if not self.desired():return False
        pref=self.host.adaptive.preference if self.host.adaptive else self.host.cfg["codec"]
        if self.usb and self.host.ext and self.host.ext.preference!="auto":pref=self.host.ext.preference
        config=(w,h,fps,pref,self.epoch)
        if config!=self.config:
            choice=select_ten(self.caps,pref,w,h,fps)
            if not choice:
                self.failed="没有共同的 10-bit 编解码模式，使用 SDR 色调映射"
                return False
            name,backend,rate=choice
            self.codec=open_encoder(backend,w,h,rate,min(32000000,max(3000000,w*h*rate//9)),True)
            self.max_rate=rate
            self.encoder=backend
            self.index=0
            self.config=config
            self.need_key=True
        return self.desired() and config==self.config

    def submit(self,frame,target):
        if not self.desired() or not self.codec or self.config[-1]!=self.epoch:return
        if self.sent-self.ack>=3:
            if time.monotonic()-self.last_ack>3:self.failed="HDR 画面确认超时"
            return
        if not self.capacity.acquire(False):return
        epoch=self.epoch
        queued=False
        try:
            frame.pts=self.index
            frame.time_base=self.codec.time_base
            self.index+=1
            if self.need_key:
                frame.pict_type=av.video.frame.PictureType.I
                self.need_key=False
            packets=self.codec.encode(frame)
            if not packets:return
            data=b"".join(bytes(p) for p in packets)
            self.host.loop.call_soon_threadsafe(self._deliver,epoch,target,data,packets[0].is_keyframe)
            queued=True
        except (av.FFmpegError,OSError,ValueError,RuntimeError):
            self.failed="HDR 编码失败"
        finally:
            if not queued:self.capacity.release()

    def _deliver(self,epoch,target,data,key):
        try:
            ch=self.channel
            if epoch!=self.epoch or not self.desired() or not self.host.ext or self.host.ext.color is not self or not self.host.ext.allowed():return
            if target!=self.host.current_display() or ch.bufferedAmount>262144 or self.sent-self.ack>=3:
                self.need_key=True
                return
            if not data or len(data)>4194304:
                self.change("HDR 帧超出传输上限")
                return
            if self.need_key and not key:return
            w,h=self.config[:2]
            flags=(1 if self.encoder.startswith("hevc") else 2)|(4 if key else 0)
            if not self.sent:self.last_ack=time.monotonic()
            self.sent+=1
            self.stamps[self.sent]=time.monotonic()
            pts=time.monotonic_ns()//1000
            for i in range(0,len(data),24576):
                ch.send(struct.pack(">BBHHIIIIQ",1,flags,w,h,epoch,self.sent,i,len(data),pts)+data[i:i+24576])
            self.bounds=target
            if not self.usb:self.host.track.bounds=target
            self.bytes+=len(data)
        except Exception:
            self.change("HDR 发送异常")
        finally:self.capacity.release()

    def sample(self):
        if self.info!="PQ" or not self.config:return False
        now=time.monotonic()
        if self.sent and now-self.last_ack>3:
            self.change("HDR 解码超时，恢复 SDR")
            return False
        if self.last_sample:
            at,frames,total=self.last_sample
            dt=max(.01,now-at)
            self.host.metric_values=(f"{(self.sent-frames)/dt:.1f}",f"{self.config[0]}×{self.config[1]}",
                f"{(self.bytes-total)*8/dt/1e6:.2f} Mbps","N/A","N/A",self.encoder)
            self.host.metrics=" · ".join(self.host.metric_values)
        self.last_sample=now,self.sent,self.bytes
        return True

