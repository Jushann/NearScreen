"""Opus arrives decoded by aiortc. No recording, default speaker or loopback fallback."""
import asyncio
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pyaudiowpatch as pa
from av import AudioResampler
from aiortc.mediastreams import MediaStreamError
import math


def virtual_pair(api):
    host=api.get_host_api_info_by_type(pa.paWASAPI)
    devices=[d for d in api.get_device_info_generator()
             if d["hostApi"]==host["index"] and not d.get("isLoopbackDevice")]
    # Require both ends of a known virtual cable. Never infer a route from "virtual" alone.
    for prefix in ("cable","cable-a","cable-b","cable-c","cable-d"):
        def endpoint(direction,channels):
            return next((d for d in devices if d[channels]>0 and
                d["name"].lower().startswith(prefix+" "+direction+" (") and
                "vb-audio" in d["name"].lower()),None)
        render=endpoint("input","maxOutputChannels")
        capture=endpoint("output","maxInputChannels")
        if render and capture and render["index"]!=host["defaultOutputDevice"]:
            return render,capture


class Voice:
    def __init__(self,host):
        self.host=host
        self.worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="mic-route")
        self.api=self.stream=None
        self.pending=deque(maxlen=4)
        self.remainder=b""
        self.enabled=self.muted=False
        self.device=""
        self.task=None
        self.frames=self.level=0
        self.pts=None
        self.last=0
        self.epoch=0
        self.route="off"

    def state(self):
        return dict(allowed=bool(self.host.cfg["mic"] and self.task and not self.task.done()),
                    enabled=self.enabled,muted=self.muted,route=self.route,
                    device=self.device,level=self.level if time.monotonic()-self.last<1 else 0,
                    frames=self.frames,pts=self.pts)

    def _callback(self,_,count,clock,status):
        need=count*self.channels*2
        if not self.enabled or self.muted:
            self.remainder=b""
            return bytes(need),pa.paContinue
        while len(self.remainder)<need and self.pending:
            self.remainder+=self.pending.popleft()
        block=self.remainder[:need]
        self.remainder=self.remainder[need:]
        return block.ljust(need,b"\0"),pa.paContinue

    def _close(self):
        if self.stream:
            try:self.stream.close()
            finally:self.stream=None
        if self.api:
            self.api.terminate()
            self.api=None
        self.pending.clear()
        self.remainder=b""

    def _probe(self,start):
        self._close()
        try:
            self.api=pa.PyAudio()
            pair=virtual_pair(self.api)
            if not pair:return ""
            out,capture=pair
            if start:
                self.channels=min(2,out["maxOutputChannels"])
                self.stream=self.api.open(format=pa.paInt16,channels=self.channels,rate=48000,
                    output=True,output_device_index=out["index"],frames_per_buffer=960,
                    stream_callback=self._callback)
            return capture["name"]
        except Exception:return ""
        finally:
            if not self.stream:self._close()

    async def probe(self):
        epoch=self.epoch
        if not self.enabled:
            device=await self.host.loop.run_in_executor(self.worker,self._probe,False)
            if epoch==self.epoch:self.device=device

    async def consume(self,track):
        resample=AudioResampler(format="s16",layout="mono",rate=48000)
        try:
            while True:
                frame=await track.recv()
                if not self.enabled or not self.host.cfg["mic"] or not self.host.permitted():continue
                self.pts=int(frame.pts*frame.time_base*48000) if frame.pts is not None else None
                for pcm in resample.resample(frame):
                    self.frames+=1
                    self.last=time.monotonic()
                    if self.muted:continue
                    samples=pcm.to_ndarray().reshape(-1)
                    peak=int(np.max(np.abs(samples.astype(np.int32))))
                    self.level=max(0,min(100,round(100+20*math.log10(peak/32768)))) if peak else 0
                    if self.route=="virtual" and self.stream:
                        self.pending.append((samples if self.channels==1 else samples.repeat(2)).tobytes())
        except (MediaStreamError,asyncio.CancelledError):pass
        finally:
            if self.task is asyncio.current_task():self.off()

    def attach(self,track):
        self.off()
        if self.task:self.task.cancel()
        self.task=self.host.loop.create_task(self.consume(track))
        self.host.loop.create_task(self.probe())

    def command(self,ext,msg):
        action=msg.get("action")
        if action=="stop":self.off()
        elif action=="mute" and self.enabled:
            self.muted=msg.get("muted") is True
            self.pending.clear()
            self.level=0
        elif action=="start" and self.state()["allowed"] and not self.enabled:
            self.epoch+=1
            epoch=self.epoch
            self.frames=self.level=0
            self.enabled=True
            self.route="meter"
            async def route():
                device=await self.host.loop.run_in_executor(self.worker,self._probe,True)
                if self.epoch!=epoch:return
                if not ext.allowed() or not self.host.cfg["mic"]:
                    self.off()
                    return
                self.device=device
                self.route="virtual" if device else "meter"
                ext.advanced()
            self.host.loop.create_task(route())
        ext.advanced()

    def off(self):
        self.epoch+=1
        self.enabled=self.muted=False
        self.route="off"
        self.pts=None
        self.frames=self.level=0
        self.pending.clear()
        self.worker.submit(self._close)

    def detach(self):
        self.off()
        if self.task:self.task.cancel()
        self.task=None

