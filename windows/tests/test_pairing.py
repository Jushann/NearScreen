import asyncio
import json
import secrets
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pairing import Pairing, PREFIX, enc, dec, point, public, ec, AESGCM, HKDF, hashes, utils


class PairingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls=[]
        self.waiter=None
        self.pair=Pairing(self.prompt,self.connect,lambda _:None)
        self.regenerate()

    def prompt(self,name,ident,code,waiter,guest):
        self.guest=guest
        self.assertEqual(len(code),6)
        self.waiter=waiter

    async def connect(self,*args):
        self.calls.append(args)
        return {"type":"answer","sdp":"test"}

    def regenerate(self):
        self.q=json.loads(self.pair.create([], "", "")[len(PREFIX):])

    def request(self,broken_signature=False,guest=False):
        q=self.q
        phone=ec.generate_private_key(ec.SECP256R1())
        identity=ec.generate_private_key(ec.SECP256R1())
        secret=phone.exchange(ec.ECDH(),public(dec(q["k"])))
        key=HKDF(hashes.SHA256(),32,q["i"].encode(),b"NearScreen QR v1").derive(secret)
        signed=json.dumps(dict(id=q["i"],name="test",**({"guest":True} if guest else {}),offer={"type":"offer","sdp":"a=fingerprint:sha-256 test"})).encode()
        r,s=utils.decode_dss_signature(identity.sign(signed,ec.ECDSA(hashes.SHA256())))
        sig=r.to_bytes(32,"big")+s.to_bytes(32,"big")
        body=json.dumps(dict(signed=enc(signed),signature=enc(bytes(64) if broken_signature else sig),identity=enc(point(identity.public_key())))).encode()
        iv=secrets.token_bytes(12);aad=("QR1/"+q["i"]+"/in").encode()
        return dict(id=q["i"],pub=enc(point(phone.public_key())),body=enc(iv+AESGCM(key).encrypt(iv,body,aad)))

    async def test_tamper_and_identity(self):
        msg=self.request()
        raw=bytearray(dec(msg["body"]));raw[-1]^=1;msg["body"]=enc(raw)
        self.assertIsNone(await self.pair.handle(msg))
        self.assertIsNone(await self.pair.handle(self.request(True)))
        self.assertIsNone(self.waiter)
        self.assertFalse(self.calls)

    async def test_denial_and_replay(self):
        request=self.request();task=asyncio.create_task(self.pair.handle(request))
        await asyncio.sleep(0)
        self.assertFalse(self.calls)
        self.assertIsNone(await self.pair.handle(request))
        self.waiter.set_result(None);await task
        self.assertFalse(self.calls)
        self.assertIsNone(await self.pair.handle(request))

    async def test_approval_is_single_use(self):
        request=self.request();task=asyncio.create_task(self.pair.handle(request))
        await asyncio.sleep(0);self.waiter.set_result(False);await task
        self.assertEqual(len(self.calls),1)
        self.assertFalse(self.calls[0][3])
        self.assertIsNone(self.pair.private)
        self.assertIsNone(await self.pair.handle(request))

    async def test_guest_cannot_receive_trust(self):
        msg=self.request(guest=True)
        task=asyncio.create_task(self.pair.handle(msg))
        await asyncio.sleep(0)
        self.assertTrue(self.guest)
        self.assertFalse(self.calls)
        self.waiter.set_result(True)
        await task
        self.assertIs(self.calls[0][3],False)
        self.assertIsNone(await self.pair.handle(msg))

    async def test_expiration_and_regeneration(self):
        self.assertTrue(119<self.pair.deadline-time.monotonic()<=120)
        expired=self.request();self.pair.deadline=time.monotonic()-1
        self.assertIsNone(await self.pair.handle(expired))
        self.regenerate();msg=self.request();task=asyncio.create_task(self.pair.handle(msg))
        await asyncio.sleep(0);self.regenerate();await task
        self.assertFalse(self.calls)
        self.assertIsNone(await self.pair.handle(msg))

    async def test_expiry_during_consent(self):
        task=asyncio.create_task(self.pair.handle(self.request()))
        await asyncio.sleep(0);self.pair.deadline=time.monotonic()-1;self.pair.tick()
        await task
        self.assertFalse(self.calls)

