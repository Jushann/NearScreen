import json
import os
from pathlib import Path
import win32crypt

DEFAULTS=dict(hdr="auto",mic=False,privacy=False,codec="auto",clipboard="off",files=True,desktop_style="glass",glass_quality="auto",theme="dark",lan=True,wan=True,automatic=True,mouse=True,keyboard=True,audio=False,quality="720p",fps=90,
    cap=240,monitor=0,stun="stun:stun.l.google.com:19302",mqtt="wss://broker.emqx.io:8084/mqtt",
    turn="",turn_user="",turn_pass="",startup=False,tray=False,ask_on_close=True,notify=True,debug=False,logs="")

class Preferences(dict):
    def __init__(self, directory):
        super().__init__(DEFAULTS)
        self.path=Path(directory)/"preferences.bin"
        if self.path.exists():
            self.update(json.loads(win32crypt.CryptUnprotectData(self.path.read_bytes(),None,None,None,0)[1]))
    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temp=self.path.with_suffix(".tmp")
        temp.write_bytes(win32crypt.CryptProtectData(json.dumps(self).encode(),"NearScreen settings",None,None,None,0))
        os.replace(temp,self.path)

