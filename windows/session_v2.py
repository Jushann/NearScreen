"""NearScreen 2 session extensions. No signaling tokens or clipboard data go to logs."""
import json
import time

from text_clipboard import Sync
from hdr import ColorStream


class Extensions:
    def __init__(self, host, send, allowed, usb=False):
        self.host=host
        self.send_raw=send
        self.allowed=allowed
        self.usb=usb
        self.ready=False
        self.features=[]
        self.preference="auto"
        self.last_advanced=None
        self.last_video=None
        self.last_key=0
        self.last_heartbeat=None
        self.last_display=0
        self.rejected=set()
        self.local_clip=False
        self.color=ColorStream(host)
        self.color.usb=usb
        self.clip=None if usb else Sync(self)

    def send(self,op,**fields):
        if self.ready and self.allowed():
            self.send_raw(json.dumps(dict(type="ns",v=2,op=op,**fields),ensure_ascii=False))

    def displays(self):
        return dict(displays=self.host.displays,selected=self.host.current_display().get("id"))

    def video(self):
        h=self.host
        name=h.metric_values[-1]
        state=(name,h.metric_values[1],self.preference,getattr(h.track,"decoder_cap",None))
        if self.color and self.color.info=="PQ":return
        if name=="N/A" or state==self.last_video:return
        self.last_video=state
        codec={"JPEG":"jpeg","libvpx":"vp8"}.get(name,name.partition("_")[0])
        hardware=codec in ("h264","hevc","av1")
        reason="兼容编码" if not hardware else "已协商"
        if self.preference not in ("auto",codec):reason="首选格式不可用，已回退"
        self.send("video",encoder=name,codec=codec,hardware=hardware,
                  profile="baseline" if codec=="h264" else "main" if hardware else None,
                  depth=8,dimensions=h.metric_values[1],decoderLimit=state[3] if hardware else None,
                  reason=reason)

    def files_allowed(self):
        h=self.host
        device=h.trust.devices.get(h.active_id,{})
        return "file" in self.features and not self.usb and h.cfg["files"] and h.cfg["keyboard"] and device.get("keyboard",True) and device.get("files",True)

    def clipboard_mode(self):
        h=self.host
        if self.usb or "clipboard" not in self.features:return "off"
        if h.active_id is None and not self.local_clip:return "off"
        if not h.trust.devices.get(h.active_id,{}).get("clipboard",True):return "off"
        return h.cfg["clipboard"]

    def advanced(self):
        if not self.ready or not self.allowed():return
        fields={}
        if "hdr" in self.features:fields["hdr"]=self.color.state()
        if "mic" in self.features:fields["mic"]=self.host.voice.state()
        if "privacy" in self.features:fields["privacy"]=self.host.privacy.state()
        if fields and fields!=self.last_advanced:
            self.last_advanced=fields
            self.send("advanced",**fields)

    def hello(self):
        self.send("hello",features=self.features,encoder=self.host.metric_values[-1],
                  files=self.files_allowed(),clipboard=self.clipboard_mode(),
                  **self.displays())

    def handle(self,event):
        if not self.allowed() or not isinstance(event,dict):return
        if event.get("v")!=2:
            self.send("error",code="VERSION",message="请升级客户端")
            return
        op=event.get("op")
        h=self.host
        if op=="hello":
            if self.ready:return
            supported=["display","codec","hdr"] if self.usb else ["display","codec","resume","clipboard","file","mic","privacy","hdr"]
            requested=event.get("features",["display","codec","resume","clipboard","file"])
            if not isinstance(requested,list):return
            self.features=[feature for feature in supported if feature in requested[:16]]
            self.ready=True
            if self.color and h.track:h.track.color=self.color
            if not self.usb and "resume" in self.features:self.last_heartbeat=time.monotonic()
            self.hello()
            self.advanced()
            return
        if not self.ready:return
        if ((op in ("policy","clip","clipAck") and "clipboard" not in self.features)
                or (op=="display" and "display" not in self.features)
                or (op in ("codec","videoError","keyframe","decoder") and "codec" not in self.features)):
            self.send("error",code="UNSUPPORTED",message="本次会话不支持此功能")
            return
        if op in ("hdr","hdrAck","hdrError") and "hdr" in self.features:
            self.color.handle(event)
            if op!="hdrAck":self.advanced()
        elif op=="mic" and "mic" in self.features:
            h.voice.command(self,event)
        elif op=="privacy" and "privacy" in self.features:
            h.privacy.request(self,event.get("enabled") is True)
        elif op=="release" and not self.usb:
            h.release_left()
            h.touch.cancel()
        elif op=="end" and not self.usb:
            h.stop("手机主动断开")
        elif op=="ping":
            self.last_heartbeat=time.monotonic()
            self.send("pong")
        elif op=="policy" and self.clip:self.clip.policy(event.get("clipboard"))
        elif op=="clip" and self.clip:self.clip.receive(event)
        elif op=="clipAck" and self.clip:return
        elif op=="codec" and event.get("codec") in ("auto","h264","hevc","av1"):
            self.preference=event["codec"]
            if self.color:self.color.change()
            self.rejected.clear()
            if h.adaptive:
                h.adaptive.preference=h.cfg["codec"] if self.preference=="auto" else self.preference
                h.adaptive.bad.clear()
                h.adaptive.config=None
            self.last_video=None
        elif op=="decoder":
            name=event.get("name")
            if isinstance(name,str) and name.isprintable():h.decoder_info=name[:70]
        elif op=="videoError":
            name=event.get("codec")
            if name in ("h264","hevc","av1"):
                self.rejected.add(name)
                if h.adaptive:
                    h.adaptive.bad.add(name)
                    h.adaptive.config=None
        elif op=="keyframe":
            if h.sender and not self.usb and time.monotonic()-self.last_key>.5:
                self.last_key=time.monotonic()
                h.sender._send_keyframe()
        elif op=="display":
            if time.monotonic()-self.last_display<.35:
                self.send("error",code="BUSY",message="请稍候再切换显示器")
                return
            self.last_display=time.monotonic()
            if not isinstance(event.get("id"),str) or not h.select_display(event.get("id")):
                self.send("error",code="DISPLAY_GONE",message="显示器已断开")
            self.send("display",**self.displays())
        else:
            self.send("error",code="UNSUPPORTED",message="此操作不可用")

