"""Cached artwork for the Windows dashboard. All Tk painting stays on its UI thread."""
import asyncio
from functools import lru_cache
from pathlib import Path
import time
import tkinter as tk

import customtkinter as c
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps, ImageTk

BG = ("#EAF1FA", "#10192C")
CARD = ("#F7FAFF", "#1C2A43")
EDGE = ("#C6D7E9", "#354764")
INK = ("#18324D", "#F0F6FF")
MUTED = ("#48617B", "#A4B8D3")
ACCENT = ("#315D94", "#476DAB")
QUALITY = {"自动":"auto", "极致":"ultra", "均衡":"balanced", "流畅":"fast", "关闭":"off"}

def tone(pair):
    return pair[int(c.get_appearance_mode()=="Dark")]

def title_bar(root, enabled, dark):
    # DWM attributes are optional on older Windows builds. Keep the native frame.
    import ctypes
    hwnd=ctypes.c_void_p(int(root.frame(),0))
    def attribute(index,value):
        data=ctypes.c_uint32(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,index,ctypes.byref(data),4)
    if enabled:
        attribute(20,int(dark))
    for index,color in ((34,EDGE),(35,BG),(36,INK)):
        rgb=bytes.fromhex(color[int(dark)][1:])
        attribute(index,int.from_bytes(rgb,"little") if enabled else 0xffffffff)

@lru_cache(maxsize=1)
def mascot():
    path=Path(__file__).with_name("mascot.webp")
    if not path.exists():
        path=Path(__file__).resolve().parents[1]/"android/assets/mascot.webp"
    with Image.open(path) as im:
        return im.convert("RGB")

def smooth(t):
    t=np.clip(t,0,1)
    return t*t*(3-2*t)

def surface(kind, size, dark, level, scale):
    """Blur and displace the ambient texture under the glass, then composite sharp art."""
    w,h=size
    y,x=np.mgrid[0:96,0:160]/np.array([95,159])[:,None,None]
    base=np.array([25,42,69] if dark else [233,244,255])
    tint=np.array([48,38,78] if dark else [233,219,250])
    glow=np.exp(-((x-.8)**2/.25+(y-.33)**2/.42))
    colors=base+(tint-base)*x[:,:,None]+glow[:,:,None]*([9,23,37] if dark else [0,5,3])
    if level=="off":
        colors[:]=base
    if level not in ("fast","off"):
        # Highlights in the environment are diffused through the material.
        ribbon=np.exp(-((y-.84+.7*x+.08*np.sin(6*x))/.065)**2)
        colors+=ribbon[:,:,None]*([10,24,37] if dark else [14,16,17])
    backdrop=Image.fromarray(np.uint8(np.clip(colors,0,255))).resize(size,Image.Resampling.BILINEAR)
    scene=backdrop
    if level in ("balanced","ultra"):
        scene=scene.filter(ImageFilter.GaussianBlur(scale*(7 if level=="ultra" else 4)))
        if level=="ultra":
            skew=min(6*scale,w*.02)
            scene=scene.transform(size,Image.Transform.QUAD,(0,0,skew,h,w,h,w-skew,0),Image.Resampling.BILINEAR)
    if level!="off":
        pigment=(134,166,214) if dark else (255,255,255)
        scene=Image.blend(scene,Image.new("RGB",size,pigment),.06 if dark else .14)
    if kind=="hero":
        aw=max(1,int(.50*w))
        art=ImageOps.fit(mascot(),(aw,h),centering=(.52,.34))
        xx=np.linspace(0,1,aw);yy=np.linspace(0,1,h)
        alpha=smooth(xx/.45)*smooth((1-xx)/.09)
        mask=np.outer(smooth(yy/.09)*smooth((1-yy)/.12),alpha)
        scene.paste(art,(w-aw,0),Image.fromarray(np.uint8(mask*255)))
    radius=round(22*scale)
    inset=max(1,round(3*scale))
    rect=(inset,inset,max(inset,w-inset-1),max(inset,h-inset-1))
    matte=Image.new("L",size);ImageDraw.Draw(matte).rounded_rectangle(rect,radius,fill=255)
    # The unfiltered scene remains visible at the rim; only the material samples a blurred copy.
    final=Image.blend(Image.new("RGB",size,BG[int(dark)]),backdrop,.18)
    final.paste(scene,mask=matte)
    ImageDraw.Draw(final).rounded_rectangle(rect,radius,outline=EDGE[int(dark)],width=max(1,round(scale)))
    return final

class GlassCanvas(tk.Canvas):
    def __init__(self, parent, ui, kind):
        super().__init__(parent,bd=0,highlightthickness=0,bg=tone(BG))
        self.ui=ui
        self.kind=kind
        self.background=self.create_image(0,0,anchor="nw")
        self.key=None
        self.delay=None
        self.task=None
        self.bind("<Configure>",lambda _:self.refresh())
        self.bind("<Map>",lambda _:self.refresh())
        self.bind("<Destroy>",self.dispose)
    @property
    def scale(self):
        return self.ui.area._get_widget_scaling()
    def dispose(self,event):
        if event.widget!=self:return
        if self.delay:self.after_cancel(self.delay)
        if self.task:self.task.cancel()
    def refresh(self):
        w,h=self.winfo_width(),self.winfo_height()
        if min(w,h)<3 or not self.winfo_ismapped():return
        key=(self.kind,(w,h),c.get_appearance_mode()=="Dark",self.ui.material_level(),self.scale)
        if self.key==key:return
        self.key=key
        self.configure(bg=tone(BG))
        self.layout()
        if self.delay:self.after_cancel(self.delay)
        self.delay=self.after(65,self.schedule)
    def schedule(self):
        self.delay=None
        if self.task and not self.task.done():return
        async def render():
            while self.winfo_exists():
                key=self.key
                bitmap=await asyncio.to_thread(surface,*key)
                if key!=self.key:continue
                if self.kind=="hero":
                    self.scene=bitmap
                    self.button.paint()
                self.art=ImageTk.PhotoImage(bitmap,master=self)
                self.itemconfigure(self.background,image=self.art)
                break
        self.task=self.ui.h.loop.create_task(render())

class Navigation(GlassCanvas):
    def __init__(self,parent,ui,pages):
        super().__init__(parent,ui,"nav")
        self.pages=list(pages);self.items=[];self.target=0;self.current=0.;self.job=None
        self.configure(takefocus=True,cursor="hand2")
        self.logo=self.create_text(0,0,anchor="w",text="NearScreen")
        self.platform=self.create_text(0,0,anchor="w",text="Windows 共享端")
        self.pill=self.create_polygon(0,0,1,1,2,0,smooth=True,splinesteps=20)
        for name,glyph in pages.items():
            self.items.append((self.create_text(0,0,text=glyph),self.create_text(0,0,text=name,anchor="w")))
        self.hover=None
        self.bind("<Motion>",lambda e:self.highlight(self.hit(e)))
        self.bind("<Leave>",lambda _:self.highlight(None))
        self.bind("<Button-1>",self.click)
        for key,step in [("<Up>",-1),("<Down>",1)]:
            self.bind(key,lambda _,d=step:ui.show(self.pages[(self.target+d)%len(self.pages)]))
        self.bind("<FocusIn>",lambda _:self.colors());self.bind("<FocusOut>",lambda _:self.colors())
    def hit(self,event):
        i=int((event.y/self.scale-102)//53)
        return i if 0<=i<len(self.pages) and 9*self.scale<event.x<self.winfo_width()-9*self.scale else None
    def click(self,event):
        i=self.hit(event)
        if i is not None:self.focus_set();self.ui.show(self.pages[i])
    def highlight(self,i):
        if self.hover!=i:self.hover=i;self.colors()
    def colors(self):
        for i,items in enumerate(self.items):
            for item in items:self.itemconfigure(item,fill=tone(INK if i in (self.hover,self.target) else MUTED))
        self.itemconfigure(self.pill,fill=tone(("#C4DDF7","#354E78")),outline=tone(("#A5C4E4","#59739B") if self.focus_get()!=self else ("#5587C1","#92B8EB")))
    def position(self):
        s=self.scale;l=9*s;r=self.winfo_width()-l;y=(103+self.current*53)*s;b=y+44*s;d=22*s
        self.coords(self.pill,l+d,y,r-d,y,r,y,r,y+d,r,b,r-d,b,l+d,b,l,b,l,y+d,l,y)
    def select(self,name):
        self.target=self.pages.index(name)
        if self.job:self.after_cancel(self.job);self.job=None
        begin=time.monotonic();start=self.current;delta=self.target-start
        def move():
            self.job=None;t=min(1,(time.monotonic()-begin)/.24)
            self.current=self.target if t==1 else start+delta*(1+(t-1)**3*(1.35*t+1))
            self.position()
            if t<1:self.job=self.after(16,move)
        if self.ui.material_level() in ("off","fast") or not self.winfo_ismapped():
            self.current=self.target;self.position()
        else:move()
        self.colors()
    def dispose(self,event):
        if event.widget==self and self.job:self.after_cancel(self.job)
        super().dispose(event)
    def layout(self):
        s=self.scale
        for item,top,size,color in [(self.logo,36,19,INK),(self.platform,63,11,MUTED)]:
            self.coords(item,16*s,top*s);self.itemconfigure(item,font=("Segoe UI",-round(size*s),"bold" if item==self.logo else "normal"),fill=tone(color))
        for i,(glyph,label) in enumerate(self.items):
            y=(125+53*i)*s
            self.coords(glyph,32*s,y);self.coords(label,54*s,y)
            self.itemconfigure(glyph,font=("Segoe UI Symbol",-round(18*s)))
            self.itemconfigure(label,font=("Microsoft YaHei UI",-round(15*s)))
        self.position();self.colors()

class PairCard(GlassCanvas):
    def __init__(self,parent,ui):
        super().__init__(parent,ui,"hero")
        self.plate=self.create_polygon(0,0,1,1,2,0,smooth=True,splinesteps=24,fill="white",outline="")
        self.qimage=tk.Label(self,bd=0,bg="white",fg="#40516B",text="生成中")
        self.board=self.create_window(0,0,window=self.qimage,anchor="center")
        self.title=self.create_text(0,0,anchor="w",text="一次性安全配对")
        self.count=self.create_text(0,0,anchor="w",text="生成中")
        self.button=ui.btn(self,"重新生成二维码",ui.h.generate)
        self.button.configure(bg_color=("#E7EDF9","#232E49"))
        self.action=self.create_window(0,0,window=self.button,anchor="w")
    def layout(self):
        s=self.scale;h=self.winfo_height();w=self.winfo_width()
        side=max(40,min(h-26*s,w*.34))
        l=14*s;t=(h-side)/2;r=l+side;b=t+side;d=12*s
        self.coords(self.plate,l+d,t,r-d,t,r,t,r,t+d,r,b-d,r,b,r-d,b,l+d,b,l,b,l,b-d,l,t+d,l,t)
        self.coords(self.board,l+side/2,h/2)
        self.qr_limit=max(1,int(side)-8)
        self.ui.fit_qr(self.qr_limit)
        x=side+29*s
        for item,dy,size,color in [(self.title,-35,19,INK),(self.count,-4,13,MUTED)]:
            self.coords(item,x,h/2+dy*s)
            self.itemconfigure(item,fill=tone(color),font=("Microsoft YaHei UI",-round(size*s),"bold" if item==self.title else "normal"))
        self.coords(self.action,x,h/2+36*s)
