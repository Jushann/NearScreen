import asyncio
import base64
import hashlib
import json
import secrets
import time
from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = "nearscreen:1:"
def enc(b):
    return base64.b64encode(b).decode("ascii")
def dec(s):
    return base64.b64decode(s, validate=True)
def point(k):
    return k.public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
def public(data):
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),data)


class Pairing:
    def __init__(self, approve, connect, audit):
        self.approve, self.connect, self.audit = approve, connect, audit
        self.id = self.private = self.waiter = None
        self.deadline = 0
        self.state = "等待生成"

    def cancel(self, state="已取消"):
        if self.waiter and not self.waiter.done():
            self.waiter.set_result(None)
        self.waiter = self.private = self.id = None
        self.state = state

    def create(self, hosts, broker, stun):
        self.cancel()
        self.id = secrets.token_hex(16)
        self.private = ec.generate_private_key(ec.SECP256R1())
        self.deadline = time.monotonic()+120
        self.state = "等待扫描"
        return PREFIX+json.dumps(dict(i=self.id,k=enc(point(self.private.public_key())),
            e=int(time.time())+120,h=hosts,m=broker,s=stun,guest=True),separators=(",",":"))

    def tick(self):
        if self.id and time.monotonic() >= self.deadline:
            self.cancel("已过期")

    async def handle(self, env):
        self.tick()
        sid = env.get("id")
        if not self.private or self.state!="等待扫描" or sid!=self.id:
            return
        try:
            cp=dec(env["pub"])
            shared=self.private.exchange(ec.ECDH(),public(cp))
            key=HKDF(hashes.SHA256(),32,sid.encode(),b"NearScreen QR v1").derive(shared)
            cipher=AESGCM(key)
            aad=("QR1/"+sid+"/").encode()
            blob=dec(env["body"])
            msg=json.loads(cipher.decrypt(blob[:12],blob[12:],aad+b"in"))
            # Android signs the exact inner request, which binds its identity, SDP and session.
            body=dec(msg["signed"])
            ident=dec(msg["identity"])
            sig=dec(msg["signature"])
            if len(sig)!=64:return
            public(ident).verify(utils.encode_dss_signature(int.from_bytes(sig[:32],"big"),
                int.from_bytes(sig[32:],"big")),body,ec.ECDSA(hashes.SHA256()))
            request=json.loads(body)
            guest=request.get("guest",False)
            if type(guest) is not bool:return
            offer=request["offer"]
            if request["id"]!=sid or offer["type"]!="offer" or "a=fingerprint:sha-256 " not in offer["sdp"]:
                return
            name="".join(c for c in str(request["name"]) if c.isprintable())[:48] or "Android"
            fingerprint=hashlib.sha256(ident).hexdigest()
            code=f"{int.from_bytes(hashlib.sha256(key+b'compare').digest()[:4],'big')%1000000:06d}"
        except (TypeError,ValueError,KeyError,InvalidSignature,InvalidTag):
            return
        self.state="等待电脑授权"
        self.private=None
        waiter=asyncio.get_running_loop().create_future()
        self.waiter=waiter
        self.audit("收到扫码请求")
        try:
            self.approve(name,fingerprint,code,waiter,guest)
            permission=await asyncio.wait_for(waiter,max(.01,self.deadline-time.monotonic()))
            if permission is None or sid!=self.id or time.monotonic()>=self.deadline:
                self.audit("扫码请求被拒绝或已失效")
                reply={"error":"电脑已拒绝或配对已失效"}
            else:
                self.state="正在协商"
                reply=await self.connect(offer,name,fingerprint,False if guest else permission,sid)
                if guest:reply=dict(reply,guest=True)
            nonce=secrets.token_bytes(12)
            encrypted=cipher.encrypt(nonce,json.dumps(reply).encode(),aad+b"out")
            return json.dumps(dict(id=sid,body=enc(nonce+encrypted))).encode()
        except asyncio.TimeoutError:
            return
        finally:
            if self.id==sid:self.cancel("已使用" if time.monotonic()<self.deadline else "已过期")

