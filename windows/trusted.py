import asyncio
import base64
import json
import os
import secrets
import socket
import time
from urllib.parse import urlparse
from pathlib import Path

import ifaddr
import paho.mqtt.client as mqtt
import win32crypt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from device_cover import wallpaper

PORT = 43729
PREFIX = "nearscreen/1/"
LIMIT = 65536


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def b64(data):
    return base64.b64encode(data).decode()


class Discovery(asyncio.DatagramProtocol):
    def __init__(self, trust):
        self.trust = trust

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if len(data) == 35 and data.startswith(b"NS1") and data[3:].decode("ascii", "ignore") in self.trust.devices:
            self.transport.sendto(data, addr)


class Trust:
    def __init__(self, loop, accept, path=None, pairing=None, prefs=None):
        self.pairing = pairing
        self.prefs = prefs if prefs is not None else {"lan":True,"wan":True,"mqtt":"wss://broker.emqx.io:8084/mqtt"}
        if not self.prefs.get("host_id"):
            self.prefs["host_id"] = secrets.token_hex(16)
            if hasattr(self.prefs,"save"):self.prefs.save()
        self.qtopic = None
        self.loop = loop
        self.accept = accept
        self.path = path or Path(os.environ["LOCALAPPDATA"]) / "NearScreen" / "trusted.bin"
        self.devices = {}
        self.tcp = self.udp = self.client = self.setup = None
        self.inflight = 0
        if self.path.exists():
            plain = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 0)[1]
            self.devices = json.loads(plain)
        self.refresh()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_bytes(win32crypt.CryptProtectData(pack(self.devices), "NearScreen", None, None, None, 0))
        temp.replace(self.path)

    def add(self, name, cloud, fingerprint=None):
        ident = secrets.token_hex(16)
        key = b64(secrets.token_bytes(32))
        self.devices[ident] = dict(name=name, key=key, seq=0, cloud=cloud, first=int(time.time()), last=int(time.time()), fingerprint=fingerprint)
        try:
            self.save()
        except Exception:
            del self.devices[ident]
            raise
        self.refresh()
        addresses = [ip.ip for adapter in ifaddr.get_adapters() for ip in adapter.ips
                     if isinstance(ip.ip, str) and not ip.ip.startswith(("127.", "169.254."))]
        return dict(type="trusted", hostId=self.prefs["host_id"], id=ident, key=key, name=socket.gethostname(),
                    hosts=addresses[:12], cloud=cloud, mqtt=self.prefs["mqtt"], stun=self.prefs.get("stun"))

    def remove(self, ident):
        previous = self.devices.pop(ident)
        try:
            self.save()
        except Exception:
            self.devices[ident] = previous
            raise
        if self.client:
            self.client.unsubscribe(PREFIX + ident + "/in")
        self.refresh()

    def refresh(self):
        qr = self.pairing and self.pairing.id
        if not self.devices and not qr:
            self.close()
            return
        if self.prefs["lan"] and not self.tcp and not self.setup:
            self.setup = self.loop.create_task(self.listen())
        if self.prefs["wan"] and (qr or any(d["cloud"] for d in self.devices.values())):
            if not self.client:
                c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets")
                self.client = c
                endpoint=urlparse(self.prefs["mqtt"])
                c.ws_set_options(path=endpoint.path or "/mqtt")
                c.tls_set()
                c.on_connect = lambda *args: self.loop.call_soon_threadsafe(self.subscribe)
                def received(client, userdata, message):
                    if len(message.payload) <= LIMIT and not message.retain:
                        self.loop.call_soon_threadsafe(self.queue, message.topic, message.payload)
                c.on_message = received
                c.connect_async(endpoint.hostname,endpoint.port or 443,45)
                c.loop_start()
            self.subscribe()
        elif self.client:
            self.stop_cloud()

    def subscribe(self):
        if self.client and self.client.is_connected():
            new_topic = PREFIX+self.pairing.id+"/in" if self.pairing and self.pairing.id else None
            if self.qtopic and self.qtopic!=new_topic:self.client.unsubscribe(self.qtopic)
            if new_topic:self.client.subscribe(new_topic,qos=1)
            self.qtopic=new_topic
            for ident, device in self.devices.items():
                if device["cloud"]:
                    self.client.subscribe(PREFIX + ident + "/in", qos=1)

    def queue(self, topic, data):
        ident = topic.split("/")[-2]
        if self.inflight < 12 and (self.devices.get(ident, {}).get("cloud") or (self.pairing and ident==self.pairing.id)):
            self.loop.create_task(self.cloud_reply(ident, data))

    async def cloud_reply(self, ident, data):
        reply = await self.handle(data, ident)
        if reply and self.client:
            self.client.publish(PREFIX + ident + "/out", reply, qos=1)

    async def listen(self):
        try:
            self.tcp = await asyncio.start_server(self.local_reply, "0.0.0.0", PORT, limit=LIMIT)
            self.udp, _ = await self.loop.create_datagram_endpoint(lambda: Discovery(self), local_addr=("0.0.0.0", PORT))
        except OSError:
            pass
        finally:
            if self.setup is asyncio.current_task():self.setup = None

    async def local_reply(self, reader, writer):
        try:
            if self.inflight < 12:
                data = await asyncio.wait_for(reader.readline(), 3)
                reply = await self.handle(data)
                if reply:
                    writer.write(reply + b"\n")
                    await writer.drain()
        except (ValueError, OSError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()

    async def handle(self, data, expected=None):
        if len(data) > LIMIT or self.inflight >= 12:
            return
        self.inflight += 1
        try:
            env = json.loads(data)
            ident = env["id"]
            if expected is not None and ident != expected:
                return
            if not self.prefs["wan" if expected else "lan"]:return
            if self.pairing and env.get("qr")==1:
                return await self.pairing.handle(env)
            device = self.devices[ident]
            cipher = AESGCM(base64.b64decode(device["key"]))
            blob = base64.b64decode(env["body"], validate=True)
            if env.get("card") == 1:
                if expected is not None:return
                challenge=cipher.decrypt(blob[:12],blob[12:],(ident+"/card-in").encode())
                if len(challenge)!=16:return
                cover=await asyncio.to_thread(wallpaper)
                if self.devices.get(ident) is not device:return
                info=pack({"hostId":self.prefs["host_id"],"wallpaper":cover})
                nonce=secrets.token_bytes(12)
                aad=(ident+"/card-out").encode()+challenge
                return pack({"body":b64(nonce+cipher.encrypt(nonce,info,aad))})
            request = json.loads(cipher.decrypt(blob[:12], blob[12:], (ident+"/in").encode()))
            seq = request["seq"]
            if type(seq) is not int or seq <= device["seq"] or abs(time.time()-request["time"]) > 180:
                return
            device["seq"] = seq
            self.save()
            answer = await self.accept(request["offer"], ident)
            if ident not in self.devices:
                return
            nonce = secrets.token_bytes(12)
            payload = pack({"seq": seq, "answer": answer})
            return pack({"id": ident, "body": b64(nonce+cipher.encrypt(nonce, payload, (ident+"/out").encode()))})
        except Exception:
            return
        finally:
            self.inflight -= 1

    def stop_cloud(self):
        c, self.client = self.client, None
        if c:
            c.disconnect()
            self.loop.run_in_executor(None,c.loop_stop)
            self.qtopic=None

    def close(self):
        if self.setup:
            self.setup.cancel()
            self.setup = None
        if self.tcp:
            self.tcp.close()
            self.tcp = None
        if self.udp:
            self.udp.close()
            self.udp = None
        self.stop_cloud()
