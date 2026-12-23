"""Low-delay hardware video and RTP payloads for negotiated desktop sessions."""
from copy import copy
from fractions import Fraction
from functools import lru_cache
import time

import av
from aiortc.codecs.h264 import H264Encoder
from aiortc.sdp import SessionDescription
from fast_vp8 import DesktopVP8

NAMES = {"h264":"H.264", "hevc":"HEVC", "av1":"AV1", "vp8":"VP8"}
MIMES = {"video/h264":"h264", "video/h265":"hevc", "video/av1":"av1", "video/vp8":"vp8"}
BACKENDS = ("nvenc","amf","qsv","mf")


def open_encoder(name, width, height, fps, bitrate, ten=False, mapped=False):
    codec, backend = name.split("_")
    ctx = av.CodecContext.create(name,"w")
    ctx.width, ctx.height, ctx.pix_fmt = width, height, "yuv420p" if backend=="nvenc" else "nv12"
    ctx.time_base, ctx.framerate = Fraction(1,fps), Fraction(fps)
    ctx.bit_rate, ctx.gop_size, ctx.max_b_frames = bitrate, fps, 0
    options = {
        "nvenc":{"preset":"p1","tune":"ull","zerolatency":"1","delay":"0","forced-idr":"1"},
        "amf":{"usage":"ultralowlatency","quality":"speed","async_depth":"1"},
        "qsv":{"preset":"veryfast","async_depth":"1","low_delay_brc":"1"},
        "mf":{"hw_encoding":"1","scenario":"display_remoting"}
    }[backend]
    if codec=="h264":
        options["profile"]="baseline"
    if mapped:
        ctx.color_primaries,ctx.color_trc,ctx.colorspace,ctx.color_range=1,1,1,1
    if ten:
        if codec not in ("hevc","av1") or backend=="mf":raise ValueError("no verified 10-bit format")
        ctx.pix_fmt="p010le"
        ctx.color_primaries,ctx.color_trc,ctx.colorspace,ctx.color_range=9,16,9,1
        if codec=="hevc":options["profile"]="main10"
    ctx.options=options
    ctx.open()
    if backend=="mf" and "hw_encoding" in ctx.options:
        raise ValueError("MFT did not accept hardware-only mode")
    return ctx


@lru_cache(maxsize=96)
def probe(name,width,height,fps,ten=False):
    """Require actual output at this configuration, not just an installed codec."""
    try:
        ctx=open_encoder(name,width,height,fps,5_000_000,ten)
        frame=av.VideoFrame(width,height,ctx.pix_fmt)
        for plane in frame.planes:
            plane.update(bytes([16 if plane==frame.planes[0] else 128])*plane.buffer_size)
        for i in range(5):
            frame.pts=i
            for p in ctx.encode(frame):
                if not p.size or not p.is_keyframe:continue
                if not ten:return True
                decoder=av.CodecContext.create("hevc" if name.startswith("hevc") else "libdav1d","r")
                decoded=decoder.decode(av.Packet(bytes(p)))+decoder.decode(None)
                return bool(decoded and decoded[0].format.components[0].bits==10
                            and decoded[0].color_primaries==9 and decoded[0].color_trc==16
                            and decoded[0].colorspace==9)
    except (av.FFmpegError,RuntimeError,ValueError,OSError):
        pass
    return False


def select_backend(codec,width,height,fps,ten=False):
    for backend in BACKENDS:
        name=codec+"_"+backend
        if name in av.codecs_available and probe(name,width,height,fps,ten):return name
    return None


def decoder_limit(caps,codec,width,height):
    if not isinstance(caps,dict):return 0
    entry=caps.get(codec)
    if not isinstance(entry,dict) or entry.get("hardware") is not True:return 0
    if entry.get("depth")!=8 or entry.get("profile")!=("baseline" if codec=="h264" else "main"):return 0
    modes=entry.get("modes")
    if not isinstance(modes,list):return 0
    return max((min(240,m[2]) for m in modes[:32] if isinstance(m,list) and len(m)==3
                and all(type(v) is int for v in m) and m[0]>=width and m[1]>=height),default=0)


def order(preference):
    return list(dict.fromkeys(([preference] if preference in ("h264","av1","hevc") else [])+
                              ["hevc","av1","h264","vp8"]))


def hevc_packets(data,mtu=1180):
    # RFC 7798, single NAL or type 49 FU, no decoding order number.
    for nal in H264Encoder._split_bitstream(data):
        if len(nal)<3:continue
        if len(nal)<=mtu:
            yield nal
            continue
        header=bytes([(nal[0]&0x81)|(49<<1),nal[1]])
        for offset in range(2,len(nal),mtu-3):
            end=offset+mtu-3
            flags=((nal[0]>>1)&63)|(128 if offset==2 else 0)|(64 if end>=len(nal) else 0)
            yield header+bytes([flags])+nal[offset:end]


def av1_packets(data,mtu=1180):
    # AV1 RTP W=1, one OBU or OBU fragment per packet. Strip temporal delimiters and size fields.
    pos=0
    while pos<len(data):
        header=data[pos]
        kind=(header>>3)&15
        start=pos
        pos+=1+int(bool(header&4))
        prefix=bytes([header&~2])+data[start+1:pos]
        if header&2:
            size=0
            for shift in range(0,56,7):
                if pos>=len(data):raise ValueError("short OBU")
                byte=data[pos];pos+=1
                size|=(byte&127)<<shift
                if byte<128:break
            else:raise ValueError("invalid OBU")
        else:size=len(data)-pos
        if pos+size>len(data):raise ValueError("invalid OBU size")
        payload=data[pos:pos+size];pos+=size
        if kind in (2,8,15):continue
        obu=prefix+payload
        for offset in range(0,len(obu),mtu-1):
            end=offset+mtu-1
            flag=16|(128 if offset else 0)|(64 if end<len(obu) else 0)|(8 if kind==1 and not offset else 0)
            yield bytes([flag])+obu[offset:end]


class AdaptiveEncoder:
    """All stateful encoding runs in aiortc's encoder executor."""
    def __init__(self,track,formats,preference,caps):
        self.track=track
        self.formats=formats
        self.preference=preference
        self.caps=caps
        self.codec=self.config=None
        self.active="vp8"
        self.fallback=DesktopVP8()
        self.bad=set()
        self.index=0
        self.last_key=0
        self._rate=6_000_000
        self.last_resize=0

    @property
    def target_bitrate(self):return self._rate

    @target_bitrate.setter
    def target_bitrate(self,value):
        self._rate=max(350000,min(int(value),48_000_000))
        self.fallback.target_bitrate=self._rate

    def select(self,config):
        w,h,fps,pref,mapped=config
        self.codec=None
        for name in order(pref):
            if name not in self.formats or name in self.bad:continue
            if name=="vp8":break
            limit=decoder_limit(self.caps,name,w,h)
            if limit<30:continue
            rate=min(limit,fps)
            encoder=select_backend(name,w,h,rate)
            if not encoder:continue
            try:
                self.codec=open_encoder(encoder,w,h,rate,self._rate,mapped=mapped)
            except (av.FFmpegError,ValueError,RuntimeError,OSError):
                continue
            self.track.decoder_cap=limit
            self.active=name
            self.index=0
            break
        else:
            if "vp8" not in self.formats:raise ValueError("no fallback")
        if self.codec is None:
            self.active="vp8"
            self.track.decoder_cap=240
        self.last_resize=time.monotonic()
        self.config=config

    def encode(self,frame,force_keyframe=False):
        config=frame.width,frame.height,self.track.settings[1],self.preference,frame.color_trc==1
        now=time.monotonic()
        reset=config!=self.config or (self.codec is not None and self.active!="vp8"
            and now-self.last_resize>3 and abs(self._rate-self.codec.bit_rate)>self.codec.bit_rate*.45)
        if reset:self.select(config)
        if self.active=="vp8":
            result=self.fallback.encode(frame,force_keyframe or reset)
            self.codec=self.fallback.codec
            return result
        timestamp,base=frame.pts,frame.time_base
        try:
            image=frame.reformat(format=self.codec.pix_fmt)
            image.time_base=self.codec.time_base
            image.pts=self.index
            self.index+=1
            if reset or force_keyframe and now-self.last_key>.22:
                image.pict_type=av.video.frame.PictureType.I
                self.last_key=now
            else:image.pict_type=av.video.frame.PictureType.NONE
            packets=self.codec.encode(image)
            if not packets:return [],timestamp
            data=b"".join(bytes(p) for p in packets)
            if self.active=="h264":
                return H264Encoder._packetize(H264Encoder._split_bitstream(data)),timestamp
            split=hevc_packets if self.active=="hevc" else av1_packets
            return list(split(data)),timestamp
        except (ValueError,RuntimeError,OSError,av.FFmpegError):
            frame.pts,frame.time_base=timestamp,base
            self.bad.add(self.active)
            self.config=None
            return self.encode(frame,True)


def install(sender,transceiver,sdp,extensions,track,default):
    """Scope extra send-only codecs to this authenticated offer. Preserve old clients' VP8 path."""
    if not isinstance(extensions,dict) or extensions.get("v")!=2:return None
    media=next((m for m in SessionDescription.parse(sdp).media if m.kind=="video"),None)
    if not media or media.direction!="recvonly":return None
    offered=media.rtp.codecs
    vp8=next((c for c in transceiver._codecs if c.mimeType.lower()=="video/vp8"),None)
    if not vp8:return None
    formats={"vp8":vp8}
    for codec in offered:
        name=MIMES.get(codec.mimeType.lower())
        if name not in ("av1","hevc","h264") or name in formats or codec.clockRate!=90000:continue
        p=codec.parameters
        if name=="h264" and (str(p.get("packetization-mode"))!="1" or not str(p.get("profile-level-id")).startswith("42")):continue
        if name=="av1" and str(p.get("profile","0"))!="0":continue
        if name=="hevc" and (str(p.get("profile-id","1"))!="1" or p.get("tx-mode","SRST")!="SRST"):continue
        codec.rtcpFeedback=[f for f in codec.rtcpFeedback if f in vp8.rtcpFeedback]
        formats[name]=codec
    if len(formats)==1:return None
    pref=extensions.get("codec","auto")
    enc=AdaptiveEncoder(track,formats,default if pref=="auto" else pref,extensions.get("decode",{}))
    # Do not use a stale RTX association across a payload-type change. Plain NACK uses the original PT.
    transceiver._codecs=list(formats.values())
    sender._RTCRtpSender__encoder=enc
    run=sender._run_rtp
    next_frame=sender._next_encoded_frame
    async def send_stream(codec):
        await run(copy(codec))
    async def next_video(codec):
        frame=await next_frame(codec)
        codec.payloadType=formats[enc.active].payloadType
        return frame
    sender._run_rtp=send_stream
    sender._next_encoded_frame=next_video
    return enc

