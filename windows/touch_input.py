import ctypes as c
from ctypes.wintypes import POINT, RECT
import math
import time

u32 = c.c_uint32
class Pointer(c.Structure):
    _fields_ = [(k,u32) for k in ("kind","id","frame","flags")] + [
        ("device",c.c_void_p),("window",c.c_void_p),
        ("pixel",POINT),("himetric",POINT),("raw",POINT),("raw_metric",POINT),
        ("time",u32),("history",u32),("input",c.c_int32),("keys",u32),
        ("counter",c.c_uint64),("button",u32)]

class Contact(c.Structure):
    _fields_ = [("pointer",Pointer),("flags",u32),("mask",u32),
                ("area",RECT),("raw_area",RECT),("orientation",u32),("pressure",u32)]

class TouchInput:
    def __init__(self):
        self.api = c.WinDLL("user32",use_last_error=True)
        self.available = bool(self.api.InitializeTouchInjection(10, 3))
        self.points = {}

    def frame(self, changes):
        contacts = (Contact * len(self.points))()
        for item,(key,xy) in zip(contacts,self.points.items()):
            item.pointer.kind = 2
            item.pointer.id = key
            item.pointer.flags = changes.get(key,0x20006)
            item.pointer.pixel = POINT(*xy)
        for _ in range(3):
            if self.api.InjectTouchInput(len(contacts),contacts):
                return True
            if c.get_last_error()!=21:break
            time.sleep(.001)
        return False

    def cancel(self):
        if self.points:
            self.frame(dict.fromkeys(self.points,0x48000))
            self.points.clear()

    def apply(self,e,bounds):
        phase=e.get("phase")
        if phase=="cancel":
            self.cancel()
            return
        key=e.get("id")
        if not self.available or not bounds or type(key) is not int or not 1<=key<=10:return
        if phase=="end":
            if key in self.points:
                if self.frame({key:0x40000}):del self.points[key]
                else:self.cancel()
            return
        if phase not in ("start","move") or (phase=="start")== (key in self.points):return
        x,y=e.get("x"),e.get("y")
        if not all(type(v) in (float,int) and math.isfinite(v) and 0<=v<=1 for v in (x,y)):return
        self.points[key]=(bounds["left"]+round(x*(bounds["width"]-1)),bounds["top"]+round(y*(bounds["height"]-1)))
        if not self.frame({key:0x10006 if phase=="start" else 0x20006}):self.cancel()
