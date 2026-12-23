"""Run with unittest on Windows. No access to the live microphone or display settings."""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import math
import unittest
from unittest.mock import Mock,patch

import numpy as np
import av

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from voice import virtual_pair
from privacy import Privacy,native
from hdr import Surface,select_ten
from video_codecs import open_encoder,select_backend
from session_v2 import Extensions


class AdvancedPermissions(unittest.TestCase):
    def test_virtual_pair(self):
        api=Mock()
        api.get_host_api_info_by_type.return_value={"index":3,"defaultOutputDevice":0}
        api.get_device_info_generator.return_value=[
            dict(hostApi=3,index=i,name=name,maxInputChannels=int(i==2),maxOutputChannels=int(i!=2))
            for i,name in enumerate(("Virtual speakers","CABLE Input (VB-Audio Virtual Cable)","CABLE Output (VB-Audio Virtual Cable)"))]
        self.assertEqual(virtual_pair(api)[1]["index"],2)
        api.get_host_api_info_by_type.return_value["defaultOutputDevice"]=1
        self.assertIsNone(virtual_pair(api))
        api.get_host_api_info_by_type.return_value["defaultOutputDevice"]=0
        api.get_device_info_generator.return_value.pop()
        self.assertIsNone(virtual_pair(api))

    def test_privacy_requires_both_permissions(self):
        host=NS(active_id=None,trust=NS(devices={"phone":{}}),cfg={"privacy":True},transfers=NS(choosing=False),
                track=NS(capture_method="DXGI"),display_input_ready=True,ext=NS(usb=False,allowed=lambda:True))
        gate=Privacy(host)
        gate.binary=Path(__file__)
        self.assertTrue(gate.denial())
        host.active_id="phone"
        self.assertTrue(gate.denial())
        host.trust.devices["phone"]["privacy"]=True
        host.cfg["privacy"]=False
        self.assertTrue(gate.denial())
        host.cfg["privacy"]=True
        self.assertFalse(gate.denial())
        host.ext.usb=True
        self.assertTrue(gate.denial())
        host.ext.usb=False
        host.track.capture_method="GDI"
        self.assertTrue(gate.denial())

    def test_old_peer_and_usb_cannot_issue_commands(self):
        host=Mock()
        ext=Extensions(host,Mock(),lambda:True,usb=True)
        ext.displays=Mock(return_value={})
        host.metric_values=("N/A",)
        ext.handle(dict(v=2,op="hello"))
        self.assertEqual(ext.features,["display","codec"])
        for op in ("mic","privacy","hdr"):
            ext.handle(dict(v=2,op=op,enabled=True,action="start",mode="on",full=True))
        host.voice.command.assert_not_called()
        host.privacy.request.assert_not_called()
        self.assertFalse(ext.color.full)

    def test_ten_bit_not_assumed(self):
        with patch("hdr.select_backend",return_value="hevc_nvenc") as probe:
            cap={"hevc":[[1280,720,59]]}
            self.assertIsNone(select_ten({},"auto",1280,720,60))
            self.assertIsNone(select_ten(cap,"auto",1920,1080,60))
            self.assertIsNone(select_ten(cap,"h264",1280,720,60))
            probe.assert_not_called()
            self.assertEqual(select_ten(cap,"auto",1280,720,120),("hevc","hevc_nvenc",59))
            probe.assert_called_once_with("hevc",1280,720,59,True)


@unittest.skipUnless(native("NearHdr.dll").is_file(),"build the Direct3D capture DLL first")
class ColorTests(unittest.TestCase):
    def setUp(self):
        self.source=Surface()
        self.target=dict(left=0,top=0,hdr=dict(white=80))
        self.pixels=np.ones((360,640,4),np.float16)
        self.addCleanup(self.source.close)

    def read(self,pq=True):
        return self.source.read(self.target,640,360,pq,self.pixels)

    def test_pq_vs_st2084_reference(self):
        levels=[0,1,10,80,100,400,1000,4000]
        for i,nits in enumerate(levels):
            self.pixels[:,i*80:(i+1)*80,:3]=nits/80
        frame=self.read()
        y=np.frombuffer(frame.planes[0],np.uint16)[:640]>>6
        uv=np.frombuffer(frame.planes[1],np.uint16)[:640]>>6
        for i,nits in enumerate(levels):
            p=(nits/10000)**(2610/16384)
            expected=64+876*((3424/4096+2413/128*p)/(1+2392/128*p))**(2523/32)
            self.assertAlmostEqual(y[80*i+40],expected,delta=1.5)
        self.assertTrue(np.all(uv==512))
        sdr=self.read(False)
        curve=np.frombuffer(sdr.planes[0],np.uint8)[40:640:80]
        self.assertTrue(np.all(np.diff(curve.astype(int))>=0))
        self.assertLess(curve[3],curve[-1])
        self.assertEqual((sdr.color_trc,sdr.colorspace,sdr.color_primaries),(1,1,1))

    def test_primary_color_conversion(self):
        self.pixels[:,:,:3]=(1,0,0)
        f=self.read()
        v=np.array([.627404,.069097,.016391])*.008
        a=v**(2610/16384)
        r,g,b=((3424/4096+2413/128*a)/(1+2392/128*a))**(2523/32)
        y=.2627*r+.6780*g+.0593*b
        uv=np.frombuffer(f.planes[1],np.uint16)[:2]>>6
        np.testing.assert_allclose(uv,[512+448*(b-y)/.9407,512+448*(r-y)/.7373],atol=1)

    def test_encoded_color_tags(self):
        tested=0
        for kind,dec in [("hevc","hevc"),("av1","libdav1d")]:
            name=select_backend(kind,640,360,60,True)
            if not name:continue
            enc=open_encoder(name,640,360,60,3000000,True)
            decoder=av.CodecContext.create(dec,"r")
            f=self.read()
            f.pts=0
            packets=enc.encode(f)+enc.encode(None)
            frames=[]
            for p in packets:frames.extend(decoder.decode(av.Packet(bytes(p))))
            frames.extend(decoder.decode(None))
            d=frames[0]
            self.assertEqual(d.format.components[0].bits,10)
            self.assertEqual((d.color_primaries,d.color_trc,d.colorspace,d.color_range),(9,16,9,1))
            self.assertAlmostEqual(float(np.frombuffer(d.planes[0],np.uint16)[24]),490,delta=5)
            tested+=1
        if not tested:self.skipTest("no available hardware 10-bit encoder")


if __name__=="__main__":unittest.main()
