"""V2. One ordered low-priority stream. Only a local picker can grant access to a path."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import time
import win32ui
from session_tools import pick_path

CHUNK=32768
LIMIT=8*1024**3
TTL=1800


class Invalid(Exception):
    pass


def safe_name(name):
    return (isinstance(name,str) and 0<len(name)<=180 and name==name.rstrip(". ")
            and not Path(name).is_reserved() and not any(c in '<>:"/\\|?*' or ord(c)<32 for c in name)
            and not any(0xd800<=ord(c)<=0xdfff for c in name))


def choose_files():
    flags=0x800|0x8|0x1000|0x200|0x80000
    dialog=win32ui.CreateFileDialog(True,None,None,flags,"所有文件 (*.*)|*.*||")
    dialog.SetOFNTitle("NearScreen · 选择发送到手机的文件（最多 16 个）")
    return [Path(path) for path in dialog.GetPathNames()] if dialog.DoModal()==1 else []


class Job:
    def __init__(self,path,upload,size=0):
        self.path,self.upload=path,upload
        self.offset=0
        self.digest=hashlib.sha256()
        self.pending=None
        self.done=False
        self.temp=self.stream=None
        self.touched=time.monotonic()
        if not safe_name(path.name):raise Invalid("NAME")
        if upload:
            if path.exists():raise Invalid("EXISTS")
            if shutil.disk_usage(path.parent).free<size+1048576:raise Invalid("SPACE")
            self.stream=tempfile.NamedTemporaryFile(dir=path.parent,prefix=".ns-",suffix=".part",delete=False)
            self.temp=Path(self.stream.name)
        else:
            if not path.is_file():raise Invalid("IO")
            info=path.stat()
            size=info.st_size
            if size>LIMIT:raise Invalid("SIZE")
            self.version=(info.st_mtime_ns,size)
            self.stream=path.open("rb")
        self.size=size

    def discard(self):
        if self.stream:
            try:self.stream.close()
            except OSError:pass
        if self.temp:
            try:self.temp.unlink(missing_ok=True)
            except OSError:pass

    def append(self,block):
        if self.done or not self.upload or not block or self.offset+len(block)>self.size:raise Invalid("OFFSET")
        if self.stream.write(block)!=len(block):raise Invalid("IO")
        self.digest.update(block)
        self.offset+=len(block)

    def read(self,offset):
        if self.upload or self.done:raise Invalid("OFFSET")
        if self.pending:
            if offset==self.offset:return self.pending
            if offset!=self.offset+len(self.pending):raise Invalid("OFFSET")
            self.digest.update(self.pending)
            self.pending=None
            self.offset=offset
        if offset!=self.offset:raise Invalid("OFFSET")
        if offset==self.size:return None
        info=os.fstat(self.stream.fileno())
        if (info.st_mtime_ns,info.st_size)!=self.version:raise Invalid("CHANGED")
        self.pending=self.stream.read(min(CHUNK,self.size-offset))
        if not self.pending:raise Invalid("IO")
        return self.pending

    def finish(self,digest):
        if self.offset!=self.size or digest!=self.digest.hexdigest():raise Invalid("HASH")
        if not self.done:
            self.stream.close()
            if self.upload:
                # On Windows rename fails if a different file won the destination race.
                if self.path.exists():raise Invalid("EXISTS")
                os.rename(self.temp,self.path)
                self.temp=None
            self.done=True


class Transfers:
    def __init__(self,host):
        self.host=host
        self.jobs={}
        self.channel=None
        self.choosing=False
        self.lock=asyncio.Lock()
        self.owner=None

    def purge(self,owner=None,expired=False):
        for key,job in list(self.jobs.items()):
            if owner is not None and key[0]!=owner:continue
            if expired and time.monotonic()-job.touched<TTL:continue
            self.jobs.pop(key)
            job.discard()

    def detach(self,retain):
        if self.channel:
            self.channel.close()
            self.channel=None
        if self.owner and (not retain or self.owner not in self.host.trust.devices):
            self.purge(self.owner)
        self.owner=None

    def attach(self,ch,ext,allowed):
        if not ext or not ext.ready or "file" not in ext.features or self.channel or not allowed() or not ch.ordered or ch.maxRetransmits is not None or ch.maxPacketLifeTime is not None:
            ch.close()
            return
        owner=self.owner=self.host.active_id or secrets.token_hex(16)
        self.channel=ch
        active=None
        queue=asyncio.Queue(18)

        def valid():
            return (self.channel is ch and ch.readyState=="open" and self.host.ext is ext
                    and ext.ready and ext.allowed() and allowed())

        @ch.on("message")
        def message(data):
            if not valid() or queue.full() or (isinstance(data,bytes) and queue.qsize()>=2) or len(data)>(CHUNK if isinstance(data,bytes) else 2048):
                ch.close()
            else:queue.put_nowait(data)

        def reply(op,**fields):
            if valid():ch.send(json.dumps(dict(v=2,op=op,**fields),ensure_ascii=False))

        async def choose(fn,*args):
            if self.choosing:raise Invalid("BUSY")
            self.host.privacy.restore("本地文件授权")
            self.choosing=True
            self.host.release_left()
            self.host.touch.cancel()
            try:
                result=await asyncio.to_thread(fn,*args)
                if not valid() or not result:raise Invalid("CANCELLED")
                return result
            finally:self.choosing=False

        async def handle(raw):
            nonlocal active
            if isinstance(raw,bytes):
                key=(owner,active)
                job=self.jobs.get(key)
                if not job:raise Invalid("EXPIRED")
                await asyncio.to_thread(job.append,raw)
                job.touched=time.monotonic()
                reply("ack",id=active,offset=job.offset)
                return
            event=json.loads(raw)
            if not isinstance(event,dict) or event.get("v")!=2:raise Invalid("VERSION")
            op=event.get("op")
            ident=event.get("id")
            if not isinstance(ident,str) or not re.fullmatch("[0-9a-f]{32}",ident):raise Invalid("INVALID")
            key=(owner,ident)
            job=self.jobs.get(key)
            if op=="pick":
                paths=await choose(choose_files)
                if len(paths)>16 or len(self.jobs)+len(paths)>64:raise Invalid("LIMIT")
                metas=[]
                try:
                    for path in paths:
                        item=await asyncio.to_thread(Job,path,False)
                        if not valid():
                            item.discard()
                            raise Invalid("CANCELLED")
                        token=secrets.token_hex(16)
                        self.jobs[owner,token]=item
                        metas.append(dict(id=token,name=path.name,size=item.size))
                except Exception:
                    for m in metas:
                        item=self.jobs.pop((owner,m["id"]),None)
                        if item:item.discard()
                    raise
                reply("list",id=ident,items=metas)
                return
            if op=="cancel":
                if job:self.jobs.pop(key).discard()
                if active==ident:active=None
                reply("cancelled",id=ident)
                return
            if op=="offer" and not job:
                size=event.get("size")
                if type(size) is not int or not 0<=size<=LIMIT:raise Invalid("SIZE")
                if not safe_name(event.get("name")):raise Invalid("NAME")
                if len(self.jobs)>=64:raise Invalid("LIMIT")
                path=await choose(pick_path,True,event["name"])
                job=await asyncio.to_thread(Job,path,True,size)
                if not valid():
                    job.discard()
                    raise Invalid("CANCELLED")
                self.jobs[key]=job
            if not job:raise Invalid("EXPIRED")
            job.touched=time.monotonic()
            if op in ("offer","resume"):
                if (op=="offer" and not job.upload) or event.get("size")!=job.size:raise Invalid("SIZE")
                active=ident
                reply("ready",id=ident,offset=job.offset,upload=job.upload,done=job.done)
            elif active!=ident:raise Invalid("INVALID")
            elif op=="next":
                offset=event.get("offset")
                if type(offset) is not int:raise Invalid("OFFSET")
                data=await asyncio.to_thread(job.read,offset)
                if data is None:reply("digest",id=ident,sha256=job.digest.hexdigest())
                elif valid():ch.send(data)
            elif op=="finish":
                await asyncio.to_thread(job.finish,event.get("sha256"))
                reply("done",id=ident,sha256=job.digest.hexdigest())
            else:raise Invalid("UNSUPPORTED")

        async def serve():
            try:
                while valid():
                    raw=await asyncio.wait_for(queue.get(),TTL)
                    async with self.lock:
                        if not valid():break
                        try:await handle(raw)
                        except Invalid as exc:reply("error",code=str(exc))
                        except FileExistsError:reply("error",code="EXISTS")
                        except (OSError,RuntimeError,win32ui.error) as exc:
                            reply("error",code="SPACE" if getattr(exc,"errno",0)==28 else "IO")
                        except (KeyError,ValueError,TypeError,RecursionError):reply("error",code="INVALID")
            except (TimeoutError,RuntimeError):pass
            finally:
                if self.channel is ch:self.channel=None
                ch.close()

        @ch.on("close")
        def closed():
            if self.channel is ch:self.channel=None
            if not queue.full():queue.put_nowait(None)

        asyncio.create_task(serve())

