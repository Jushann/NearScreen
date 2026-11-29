"""Translate one authorized keyboard panel gesture into a Windows input batch."""
import ctypes
from ctypes import wintypes

MODS = {"Ctrl": 0x11, "Shift": 0x10, "Alt": 0x12, "Win": 0x5B}
KEYS = {**MODS, **{ch: ord(ch) for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
        **{f"F{i}": 0x6F+i for i in range(1, 13)},
        "Backspace":8, "Tab":9, "Enter":13, "Pause":19, "Caps":20, "Esc":27,
        "Space":32, "PgUp":33, "PgDn":34, "End":35, "Home":36, "Left":37,
        "Up":38, "Right":39, "Down":40, "PrtScr":44, "Ins":45, "Del":46,
        "ScrLk":145, ";":186, "=":187, ",":188, "-":189, ".":190, "/":191,
        "`":192, "[":219, "\\":220, "]":221, "'":222}
EXTENDED = {"Win","PgUp","PgDn","End","Home","Left","Up","Right","Down","PrtScr","Ins","Del"}


class Keyboard(ctypes.Structure):
    _fields_ = [("vk",wintypes.WORD),("scan",wintypes.WORD),("flags",wintypes.DWORD),
                ("time",wintypes.DWORD),("extra",ctypes.c_size_t)]


class Payload(ctypes.Union):
    _fields_ = [("key",Keyboard),("mouse_space",ctypes.c_byte*(32 if ctypes.sizeof(ctypes.c_void_p)==8 else 24))]


class Input(ctypes.Structure):
    _fields_ = [("kind",wintypes.DWORD),("payload",Payload)]


def dispatch(event):
    keys=[]
    if event["type"]=="imeText":
        text=event.get("text")
        if not isinstance(text,str) or not 0<len(text)<=32:return
        raw=text.encode("utf-16-le",errors="replace")
        for i in range(0,len(raw),2):
            unit=int.from_bytes(raw[i:i+2],"little")
            for flag in (4,6):keys.append(Keyboard(0,unit,flag,0,0))
    else:
        mods,key=event.get("mods"),event.get("key")
        if not isinstance(key,str) or key not in KEYS or not isinstance(mods,list) or len(mods)>4:return
        if any(not isinstance(m,str) or m not in MODS for m in mods) or len(set(mods))!=len(mods) or key in mods:return
        if mods==["Win"] and key=="L":
            ctypes.windll.user32.LockWorkStation()
            return
        chord=[*mods,key]
        for sequence,up in ((chord,0),(reversed(chord),2)):
            for k in sequence:
                vk=KEYS[k]
                scan=ctypes.windll.user32.MapVirtualKeyW(vk,0)
                keys.append(Keyboard(vk,scan,up|int(k in EXTENDED),0,0))
    batch=(Input*len(keys))(*(Input(1,Payload(key=k)) for k in keys))
    ctypes.windll.user32.SendInput(len(batch),batch,ctypes.sizeof(Input))
