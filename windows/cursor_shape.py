import asyncio
import base64
import io
import json

import numpy as np
from PIL import Image
import win32gui
import win32ui


def cursor_shape(handle):
    _, hot_x, hot_y, mask, color = win32gui.GetIconInfo(handle)
    try:
        info = win32gui.GetObject(color or mask)
        width = info.bmWidth
        height = info.bmHeight if color else info.bmHeight // 2
    finally:
        for obj in (color, mask):
            if obj: win32gui.DeleteObject(obj)
    if not (0 < width <= 256 and 0 < height <= 256):
        raise ValueError("cursor size")
    screen = win32gui.GetDC(0)
    dc = win32gui.CreateCompatibleDC(screen)
    target = win32gui.CreateCompatibleBitmap(screen,width,height)
    previous = win32gui.SelectObject(dc,target)
    samples = []
    try:
        for rop in (0x42,0xff0062):
            win32gui.PatBlt(dc,0,0,width,height,rop)
            win32gui.DrawIconEx(dc,0,0,handle,width,height,0,0,3)
            data = win32ui.CreateBitmapFromHandle(target).GetBitmapBits(True)
            pixels = np.frombuffer(data,dtype=np.uint8).reshape(height,width,4)
            samples.append(pixels[:,:,:3][:,:,::-1].astype(np.int32))
    finally:
        win32gui.SelectObject(dc,previous)
        win32gui.DeleteObject(target)
        win32gui.DeleteDC(dc)
        win32gui.ReleaseDC(0,screen)
    black,white = samples
    alpha = np.clip(255-(white-black).max(axis=2),0,255)
    rgb = np.clip(black*255//np.maximum(1,alpha[:,:,None]),0,255)
    image = Image.fromarray(np.dstack((rgb,alpha)).astype(np.uint8))
    output = io.BytesIO()
    image.save(output,format="PNG")
    return dict(png=base64.b64encode(output.getvalue()).decode("ascii"),hotX=hot_x,hotY=hot_y)


async def share_cursor(channel, active, bounds):
    previous = None
    while active() and channel.readyState=="open":
        try:
            flags,handle,_ = win32gui.GetCursorInfo()
            monitor = bounds()
            if monitor and channel.bufferedAmount < 32768:
                visible = bool(flags & 1 and handle)
                key = (visible,handle,monitor["width"],monitor["height"])
                if key != previous:
                    data = dict(type="cursorShape",visible=visible,width=monitor["width"],height=monitor["height"])
                    if visible:data.update(cursor_shape(handle))
                    channel.send(json.dumps(data))
                    previous = key
        except (win32gui.error,win32ui.error,ValueError):
            pass
        await asyncio.sleep(.12)
