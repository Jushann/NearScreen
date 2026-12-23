"""Protocol, transport and local adapters. No desktop or real clipboard changes."""
import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import displays
import host
from text_clipboard import Sync
from transfers import Job, Invalid, safe_name
from video_codecs import av1_packets, hevc_packets, decoder_limit, order


class FileTests(unittest.TestCase):
    def test_no_path_input(self):
        for item in ["../a","..","",r"C:\Windows\a","thing:stream","CON.txt","nul","t. ","\x00a","x"*181]:
            self.assertFalse(safe_name(item),item)
        self.assertTrue(safe_name("日本語 file😀.txt"))

    def test_resume_and_verify(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"out"
            content=bytes(range(40))
            digest=hashlib.sha256(content).hexdigest()
            upload=Job(path,True,len(content))
            upload.append(content[:9])
            self.assertEqual(upload.offset,9)
            self.assertFalse(path.exists())
            upload.append(content[9:])
            with self.assertRaises(Invalid):upload.finish("bad")
            self.assertFalse(path.exists())
            upload.finish(digest)
            upload.finish(digest)
            down=Job(path,False)
            try:
                self.assertEqual(down.read(0),content)
                self.assertEqual(down.read(0),content)
                with self.assertRaises(Invalid):down.read(1)
                self.assertIsNone(down.read(40))
                down.finish(digest)
            finally:down.discard()
            self.assertEqual(path.read_bytes(),content)

    def test_no_clobber_and_cleanup(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"existing.bin"
            j=Job(path,True,0)
            path.write_bytes(b'original')
            with self.assertRaises(Invalid):j.finish(hashlib.sha256(b'').hexdigest())
            j.discard()
            self.assertEqual(list(Path(root).iterdir()),[path])
            self.assertEqual(path.read_bytes(),b'original')


class VideoTests(unittest.TestCase):
    def test_av1_strip_size_and_split(self):
        data=b"\x12\x00\x0a\x04abcd\x32\x0812345678"
        self.assertEqual(list(av1_packets(data,6)),[b"\x18\x08abcd", b"\x50\x301234",b"\x905678"])
        with self.assertRaises(ValueError):list(av1_packets(b"\x0a\x83"))

    def test_hevc_fu(self):
        data=b"\0\0\0\x01\x26\x01abcdefghij"
        packets=list(hevc_packets(data,8))
        self.assertEqual(packets,[b"\x62\x01\x93abcde", b"\x62\x01\x53fghij"])

    def test_capability_filter(self):
        caps={"hevc":dict(hardware=True,profile="main",depth=8,modes=[[1280,720,120],[2560,1440,60]])}
        self.assertEqual(decoder_limit(caps,"hevc",1280,720),120)
        self.assertEqual(decoder_limit(caps,"hevc",1920,1080),60)
        self.assertEqual(decoder_limit(caps,"hevc",3840,2160),0)
        caps["hevc"]["hardware"]=False
        self.assertEqual(decoder_limit(caps,"hevc",1280,720),0)
        self.assertEqual(order("av1"),["av1","hevc","h264","vp8"])

    def test_negative_origin_and_clamp(self):
        geometry={"left":-2560,"top":-120,"width":2560,"height":1600}
        with patch.object(host,"user32") as u:
            u.GetCursorPos.return_value=False
            host.handle_input('{"type":"move","x":0,"y":0}',geometry)
            u.SetCursorPos.assert_called_once_with(-2560,-120)
            host.handle_input('{"type":"move","x":1,"y":1}',geometry)
            u.SetCursorPos.assert_called_with(-1,1479)
            host.handle_input('{"type":"move","x":1.1,"y":1}',geometry)
            self.assertEqual(u.SetCursorPos.call_count,2)

    def test_no_virtual_mode_for_physical(self):
        with patch.object(displays,'virtual_sources',return_value=set()), \
             patch.object(displays,'inventory',return_value=[dict(id="abc",device="example")]), \
             patch.object(displays.win,'ChangeDisplaySettingsEx') as apply:
            self.assertFalse(displays.apply_virtual_mode("abc","1920×1080 · 60 Hz"))
            apply.assert_not_called()


class ClipboardTests(unittest.TestCase):
    @patch('text_clipboard.write',return_value=True)
    @patch('text_clipboard.sequence',return_value=1)
    def test_directions_dedup_no_echo(self,seq,write):
        ext=Mock()
        ext.clipboard_mode.return_value='receive'
        c=Sync(ext)
        msg=dict(source="controller",mime="text/plain",id="f"*24,text="A\n中文",size=8)
        c.receive(msg)
        write.assert_not_called()
        c.policy("receive")
        c.receive(msg)
        write.assert_not_called()
        c.policy("both")
        self.assertFalse(c.outgoing)
        c.receive(dict(msg,size=7))
        write.assert_not_called()
        c.receive(msg)
        c.receive(msg)
        write.assert_called_once_with(msg["text"])
        ext.clipboard_mode.return_value="both"
        c.policy("both")
        seq.return_value=2
        ext.send.reset_mock()
        with patch('text_clipboard.read',return_value=msg["text"]):
            c.poll()
        ext.send.assert_not_called()


if __name__=='__main__':unittest.main()
