import asyncio
import datetime as dt
import tkinter as tk
from pathlib import Path

import customtkinter as c
from PIL import Image,ImageDraw
import qrcode
import pystray
import displays
import glass_dashboard as glass
import glass_controls as controls

# CustomTkinter reads each pair as (light, dark).
BG = ("#F5F6F8", "#111214")
NAV = ("#FFFFFF", "#18191C")
CARD = ("#FFFFFF", "#202226")
FIELD = ("#ECEEF2", "#303238")
ACTIVE = ("#DEE7FA", "#343F55")
BLUE = ("#335DA9", "#405F9A")
TEXT = ("#191C22", "#F2F3F5")
MUTED = ("#525964", "#B6BAC3")
GREEN = ("#176742", "#8DDCB3")
YELLOW = ("#815600", "#F4CB69")
THEMES = {"跟随系统":"system", "白天（浅色）":"light", "夜间（深色）":"dark"}
PAGES={"首页":"⌂","设备":"▣","画质":"▤","安全":"◇","设置":"⚙"}

def stamp(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "无记录"
def icon(live=False):
    with Image.open(Path(__file__).with_name("NearScreen.ico")) as source:
        im = source.ico.getimage((64,64)).convert("RGBA")
    if live:
        ImageDraw.Draw(im).ellipse((42,42,63,63), fill=GREEN[1], outline=NAV[1], width=2)
    return im

class Dashboard:
    def __init__(self,h):
        self.h=h;self.root=h.root;self.frames={};self.nav={};self.prompt=None;self.tray=None;self.close_prompt=None
        self.selected=None;self.qr_epoch=0;self.last_live=False;self.tick_job=None
        self.qr_bitmap=None;self.image=None;self.qr_size=None
        self.cache={};self.tiles=[];self.nav_canvas=None;self.hero=None
        self.glass=h.cfg["desktop_style"]=="glass"
        c.set_appearance_mode(h.cfg["theme"])
        r=self.root;r.title("NearScreen 1.6  ·  Windows 共享端");r.geometry("1040x720" if self.glass else "960x680");r.minsize(800,560)
        from PIL import ImageTk
        self.win_icon=ImageTk.PhotoImage(icon());r.iconphoto(True,self.win_icon)
        r.grid_columnconfigure(1,weight=1);r.grid_rowconfigure(0,weight=1)
        self.build()
        self.show("首页");self.tick()
        r.protocol("WM_DELETE_WINDOW",self.close_window)

    def build(self):
        r=self.root
        r.glass_level=self.material_level()
        self.panel=controls.Card if self.glass else c.CTkFrame
        self.button=controls.Button if self.glass else c.CTkButton
        self.switch=controls.Switch if self.glass else c.CTkCheckBox
        self.checkbox=controls.Checkbox if self.glass else c.CTkCheckBox
        self.segment=controls.Segments if self.glass else c.CTkSegmentedButton
        self.entry=controls.Entry if self.glass else c.CTkEntry
        self.textbox=controls.Textbox if self.glass else c.CTkTextbox
        self.window=controls.Dialog if self.glass else c.CTkToplevel
        self.bg=glass.BG if self.glass else BG
        r.configure(fg_color=self.bg)
        if self.glass:
            sidebar=c.CTkFrame(r,width=148,fg_color=self.bg,corner_radius=0)
            sidebar.grid(row=0,column=0,sticky="ns",padx=(14,4),pady=14)
            sidebar.pack_propagate(False)
            self.nav_canvas=glass.Navigation(sidebar,self,PAGES)
            self.nav_canvas.pack(fill="both",expand=True)
        else:
            sidebar=c.CTkFrame(r,width=148,fg_color=NAV,corner_radius=0);sidebar.grid(row=0,column=0,sticky="nsew")
            sidebar.grid_propagate(False);sidebar.grid_columnconfigure(0,weight=1)
            c.CTkLabel(sidebar,text="NearScreen",font=("Segoe UI",21,"bold")).grid(row=0,column=0,pady=(26,0))
            c.CTkLabel(sidebar,text="1.6  /  Windows 共享端",text_color=MUTED,font=("Microsoft YaHei UI",11)).grid(row=1,column=0,pady=(0,23))
            for n,(name,glyph) in enumerate(PAGES.items(),2):
                b=c.CTkButton(sidebar,text=glyph+"    "+name,anchor="w",width=108,height=39,text_color=TEXT,fg_color="transparent",hover_color=ACTIVE,command=lambda k=name:self.show(k))
                b.grid(row=n,column=0,padx=10,pady=3,sticky="ew");self.nav[name]=b
        self.sidebar=sidebar
        self.area=c.CTkFrame(r,fg_color=self.bg);self.area.grid(row=0,column=1,sticky="nsew")
        if self.glass:
            self.footer=c.CTkFrame(r,fg_color=glass.CARD,corner_radius=0,height=30)
            self.footer_parts=[]
            for i in range(5):
                indicator=self.label(self.footer,"",12)
                indicator.pack(side="left",padx=(15 if i==0 else 7,5))
                self.footer_parts.append(indicator)
        else:
            self.footer=c.CTkLabel(r,text="",fg_color=NAV,text_color=MUTED,anchor="w",height=28)
        self.footer.grid(row=1,column=0,columnspan=2,sticky="ew")
        for name,title in zip(PAGES,["远程连接","可信设备管理","共享画质","安全与权限","通用设置"]):
            if self.glass and name=="首页":
                f=c.CTkFrame(self.area,fg_color=self.bg)
            elif self.glass:f=controls.ScrollPage(self.area)
            else:
                f=controls.ClassicScrollPage(self.area,fg_color=self.bg,corner_radius=0)
            self.frames[name]=f
            top=c.CTkFrame(f,fg_color="transparent")
            if self.glass and name=="首页":
                f.grid_columnconfigure(0,weight=1);f.grid_rowconfigure(1,weight=1)
                top.grid(row=0,column=0,sticky="ew",padx=15,pady=(13,6))
            else:top.pack(fill="x",padx=15,pady=(16,8))
            self.label(top,title,24 if self.glass else 22).pack(side="left")
            if name=="首页":
                self.badge=self.label(top,"等待连接",13,GREEN)
                if self.glass:self.badge.configure(fg_color=glass.CARD,corner_radius=15,width=102,height=30,anchor="center")
                self.badge.pack(side="right")
        self.home();self.device_page();self.quality();self.security();self.general()

    def material_level(self):
        level=self.h.cfg["glass_quality"]
        if level=="auto":
            return "fast" if self.h.usb_live or self.h.pc else "balanced"
        return level

    def switch_style(self,style):
        new=style=="Liquid Glass"
        if new==self.glass:return
        h=self.h
        offer=h.offer.get("1.0","end-1c");answer=h.answer.get("1.0","end-1c")
        grant=h.grant.cget("state")
        pending={k:v.get() for k,v in self.entries.items()}
        h.setting("desktop_style","glass" if new else "classic")
        self.sidebar.destroy();self.area.destroy();self.footer.destroy()
        self.glass=new;self.frames={};self.nav={};self.pickers=[];self.tiles=[]
        self.hero=self.nav_canvas=None;self.selected=None;self.cache.clear();self.qr_size=None;self.qr_theme=None
        self.build()
        h.offer.insert("1.0",offer);h.show_answer(answer);h.grant.configure(state=grant)
        for k,v in pending.items():self.entries[k].delete(0,"end");self.entries[k].insert(0,v)
        if not new and self.qr_bitmap is not None:self.fit_qr(round(200*self.area._get_widget_scaling()))
        self.show("设置")
    def label(self,p,text,size=14,color=TEXT):
        if self.glass and color in (TEXT,MUTED):color=glass.INK if color==TEXT else glass.MUTED
        return c.CTkLabel(p,text=text,text_color=color,font=("Microsoft YaHei UI",size),anchor="w",justify="left")
    def card(self,p,title):
        box=self.panel(p,fg_color=glass.CARD if self.glass else CARD,border_color=glass.EDGE if self.glass else CARD,border_width=int(self.glass),corner_radius=18 if self.glass else 13);box.pack(fill="x",padx=12,pady=5)
        self.label(box,title,16).pack(anchor="w",padx=15,pady=(9,3))
        return box
    def btn(self,p,text,command,color=BLUE):
        if self.glass:
            role="secondary" if color==FIELD else "primary"
            if color not in (FIELD,BLUE) or text in ("终止会话","撤销信任","全部撤销","撤销","直接退出应用","断开"):
                role="danger"
            return controls.Button(p,text,command,role=role)
        return self.button(p,text=text,corner_radius=6,width=88,height=30,fg_color=color,text_color=TEXT if color==FIELD else "#FFFFFF",hover_color=ACTIVE if color==FIELD else "#324E87",command=command)
    def option_menu(self,parent,**options):
        if self.glass:
            return controls.Combo(parent,**options)
        return c.CTkOptionMenu(parent,**options)

    def row(self,p):
        f=c.CTkFrame(p,fg_color="transparent");f.pack(fill="x",padx=14,pady=5);return f
    def show(self,name):
        if self.selected:self.frames[self.selected].pack_forget()
        self.frames[name].pack(fill="both",expand=True);self.selected=name
        if self.nav_canvas:self.nav_canvas.select(name)
        for k,b in self.nav.items():b.configure(fg_color=ACTIVE if k==name else "transparent")
        if name=="设备":self.devices()
    def home(self):
        if self.glass:
            self.glass_home()
            return
        f=self.frames["首页"];box=self.card(f,"扫描二维码连接电脑")
        line=self.row(box);self.qimage=tk.Label(line,text="",bg=CARD[0],fg=MUTED[0],bd=0);self.qimage.pack(side="left",padx=(0,18),pady=(0,4))
        info=c.CTkFrame(line,fg_color="transparent");info.pack(side="left",fill="both",expand=True)
        self.label(info,"一次性安全配对",16).pack(anchor="w",pady=(26,2))
        self.count=self.label(info,"生成中",13,MUTED);self.count.pack(anchor="w")
        self.btn(info,"重新生成二维码",self.h.generate).pack(anchor="w",pady=11)
        box=self.card(f,"共享状态");self.session=self.label(box,"",13,MUTED);self.session.pack(anchor="w",padx=15)
        self.stop_btn=self.btn(box,"停止共享",lambda:self.h.stop("已停止共享"),"#953744");self.stop_btn.pack(anchor="w",padx=15,pady=(4,9))
        box=self.card(f,"连接性能");self.metrics=self.label(box,"N/A",13,MUTED);self.metrics.pack(anchor="w",padx=15,pady=(0,10))
    def glass_home(self):
        page=self.frames["首页"]
        panel=c.CTkFrame(page,fg_color=self.bg,height=212)
        panel.grid(row=1,column=0,sticky="nsew",padx=13,pady=5)
        panel.pack_propagate(False)
        self.hero=glass.PairCard(panel,self);self.hero.pack(fill="both",expand=True)
        self.qimage=self.hero.qimage
        box=self.panel(page,fg_color=glass.CARD,border_width=1,border_color=glass.EDGE,corner_radius=18)
        box.grid(row=2,column=0,sticky="ew",padx=13,pady=(7,3))
        head=self.row(box);self.label(head,"共享状态",16).pack(side="left")
        self.stop_btn=self.btn(head,"停止共享",lambda:self.h.stop("已停止共享"),("#A73A52","#82384D"))
        self.stop_btn.pack(side="right")
        details=c.CTkFrame(box,fg_color="transparent")
        details.pack(fill="x",padx=15,pady=(0,10))
        self.session_fields=[]
        for i,title in enumerate(("连接状态","共享显示器","连接方式","当前设备","会话时长","授权状态")):
            details.grid_columnconfigure(i%3,weight=1,uniform="session")
            field=c.CTkFrame(details,fg_color="transparent")
            field.grid(row=i//3,column=i%3,sticky="ew",pady=2)
            caption=self.label(field,title,11,glass.MUTED);caption.configure(height=17);caption.pack(anchor="w")
            value=self.label(field,"—",13);value.configure(height=22);value.pack(anchor="w",fill="x")
            self.session_fields.append(value)
        self.performance_title=self.label(page,"连接性能",15)
        self.performance_title.grid(row=3,column=0,sticky="w",padx=17,pady=(5,0))
        group=c.CTkFrame(page,fg_color=self.bg)
        group.grid(row=4,column=0,sticky="ew",padx=10,pady=(0,8))
        self.metric_values=[]
        for title in ("FPS","分辨率","码率","RTT","丢包","编码"):
            tile=self.panel(group,fg_color=glass.CARD,border_width=1,border_color=glass.EDGE,corner_radius=14)
            caption=self.label(tile,title,11,glass.MUTED);caption.configure(height=17);caption.pack(anchor="w",padx=10,pady=(6,0))
            value=self.label(tile,"N/A",16);value.configure(height=24);value.pack(anchor="w",padx=10,pady=(0,6))
            self.metric_values.append(value);self.tiles.append(tile)
        columns=0
        def arrange(event):
            nonlocal columns
            n=6 if event.width/self.area._get_widget_scaling()>=780 else 3
            if n==columns:return
            columns=n
            for i in range(6):group.grid_columnconfigure(i,weight=int(i<n),uniform="metrics" if i<n else "")
            for i,tile in enumerate(self.tiles):tile.grid(row=i//n,column=i%n,sticky="nsew",padx=3,pady=3)
        group.bind("<Configure>",arrange)

    def fit_qr(self,limit):
        if self.qr_bitmap is None:return
        modules=self.qr_bitmap.width//5
        size=modules*max(1,limit//modules)
        if size==self.qr_size:return
        from PIL import ImageTk
        self.image=ImageTk.PhotoImage(self.qr_bitmap.resize((size,size),Image.Resampling.NEAREST),master=self.root)
        self.qimage.configure(image=self.image,text="")
        self.qr_size=size

    async def draw_qr(self,data,epoch):
        def build():
            qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L,box_size=5,border=4)
            qr.add_data(data);qr.make(fit=True);return qr.make_image().convert("RGB")
        image=await asyncio.to_thread(build)
        if epoch!=self.qr_epoch or not self.h.pair.id:return
        self.qr_bitmap=image;self.qr_size=None
        limit=round(200*self.area._get_widget_scaling())
        if self.glass:limit=max(1,getattr(self.hero,"qr_limit",limit))
        self.fit_qr(limit)
    def new_qr(self,data):
        self.qr_epoch+=1;self.h.loop.create_task(self.draw_qr(data,self.qr_epoch))
    def device_page(self):
        self.cards=c.CTkFrame(self.frames["设备"],fg_color="transparent");self.cards.pack(fill="x")
    def devices(self):
        for w in self.cards.winfo_children():w.destroy()
        h=self.h
        if not h.trust.devices:
            if self.glass:
                box=self.card(self.cards,"暂无可信设备")
                self.label(box,"首次扫码时，可在电脑授权窗口选择信任设备。",13,MUTED).pack(anchor="w",padx=15,pady=(0,12))
            else:self.label(self.cards,"暂无可信设备",15,MUTED).pack(anchor="w",padx=16)
        for ident,d in list(h.trust.devices.items()):
            box=self.card(self.cards,d["name"]+"   ·   "+ident[-6:])
            live=h.pc is not None and h.pc.connectionState=="connected" and h.active_id==ident
            self.label(box,("本次已连接" if live else "未连接到本机")+"   ·   Android   ·   自动重连"+("开启" if d.get("auto",True) else "关闭"),13,GREEN if live else MUTED).pack(anchor="w",padx=14)
            self.label(box,"首次 "+stamp(d.get("first"))+"    最近 "+stamp(d.get("last")),12,MUTED).pack(anchor="w",padx=14)
            row=self.row(box)
            for label,action in [("重命名",self.rename),("权限",self.permissions),("修改授权",self.edit_device),("断开",lambda i:h.stop("已停止共享")),("撤销信任",self.revoke)]:
                b=self.btn(row,label,lambda i=ident,fn=action:fn(i),FIELD);b.configure(width=74)
                if label=="断开" and not live:b.configure(state="disabled")
                b.pack(side="left",padx=2)
    def dialog(self,title,text,action=None,initial=None,positive="确定"):
        self.h.privacy.restore("本地确认窗口")
        w=self.window(self.root,fg_color=self.bg);w.title(title);w.transient(self.root);w.grab_set()
        self.label(w,text,14).pack(anchor="w",padx=20,pady=14)
        entry=None
        if initial is not None:
            entry=self.entry(w,width=300);entry.insert(0,initial);entry.pack(padx=18,pady=4);entry.focus()
        def confirm():
            value=entry.get() if entry is not None else None
            w.destroy()
            if action:action(value)
        row=self.row(w)
        if action:self.btn(row,"取消",w.destroy,FIELD).pack(side="left")
        self.btn(row,positive,confirm).pack(side="right")
    def rename(self,i):
        def apply(value):
            if value.strip() and i in self.h.trust.devices:self.h.change_device(i,{"name":value.strip()[:48]})
        self.dialog("重命名","设备名称",apply,self.h.trust.devices[i]["name"])
    def permissions(self,i):
        d=self.h.trust.devices[i];bits=["观看屏幕"]
        if d.get("mouse",True):bits.append("鼠标")
        if d.get("keyboard",True):bits.append("键盘")
        if d.get("files",True) and d.get("keyboard",True):bits.append("文件")
        if d.get("clipboard",True):bits.append("剪贴板")
        if d.get("privacy",False):bits.append("隐私屏幕")
        self.dialog("已授权权限","、".join(bits)+"\n同时受全局安全设置限制。")
    def edit_device(self,i):
        w=self.window(self.root,fg_color=self.bg);w.title("修改设备授权");w.transient(self.root);w.grab_set()
        d=self.h.trust.devices[i];vs={}
        for k,t in [("auto","可信自动重连"),("cloud","允许跨网重连"),("mouse","鼠标"),("keyboard","键盘"),("files","文件传输"),("clipboard","文本剪贴板"),("privacy","允许请求隐私屏幕")]:
            v=tk.BooleanVar(master=w,value=d.get(k,k!="privacy"));vs[k]=v;self.switch(w,text=t,variable=v).pack(anchor="w",padx=20,pady=7)
        def save():
            if i in self.h.trust.devices:self.h.change_device(i,{k:v.get() for k,v in vs.items()})
            w.destroy()
        self.btn(w,"保存",save).pack(pady=12)
    def revoke(self,i):
        self.dialog("撤销信任","撤销该设备的重连凭据并断开其会话？",lambda _:self.h.revoke(i) if i in self.h.trust.devices else None,positive="撤销")
    def quality(self):
        h=self.h;f=self.frames["画质"];box=self.card(f,"默认画质")
        codecs={"自动":"auto","H.264":"h264","HEVC":"hevc","AV1":"av1"}
        codec_row=self.row(box)
        self.label(codec_row,"首选视频编码").pack(side="left")
        self.encoder_picker=self.option_menu(codec_row,values=list(codecs),command=lambda label:h.setting("codec",codecs[label]))
        self.encoder_picker.set(next((k for k,v in codecs.items() if v==h.cfg["codec"]),"自动"))
        self.encoder_picker.pack(side="right")
        color_row=self.row(box)
        self.label(color_row,"动态范围").pack(side="left")
        modes={"自动 HDR":"auto","开启 HDR":"on","SDR 模式":"sdr"}
        color=self.option_menu(color_row,values=list(modes),command=lambda label:h.setting("hdr",modes[label]))
        color.set(next(k for k,v in modes.items() if v==h.cfg["hdr"]))
        color.pack(side="right")
        self.color_label=self.label(box,"",12,MUTED)
        self.color_label.pack(anchor="w",padx=15)
        self.decoder_label=self.label(box,"",12,MUTED)
        self.decoder_label.pack(anchor="w",padx=15)
        self.quality_var=tk.StringVar(value=h.cfg["quality"])
        choices=["360p","720p","1080p","2K","4K","原画"]
        if self.quality_var.get()=="native":self.quality_var.set("原画")
        self.segment(box,values=choices,variable=self.quality_var,command=lambda x:h.setting("quality","native" if x=="原画" else x)).pack(fill="x",padx=14,pady=8)
        for k,t in [("fps","默认帧率"),("cap","最高帧率")]:
            row=self.row(box);self.label(row,t).pack(side="left")
            b=self.option_menu(row,values=["30","60","90","120","240"],command=lambda x,key=k:h.setting(key,int(x)));b.set(str(h.cfg[k]));b.pack(side="right")
        self.label(box,"跨网 P2P 超过 60 FPS 时自动调整分辨率以保持流畅。原画保留屏幕分辨率。",12,MUTED).pack(anchor="w",padx=14,pady=6)
        monitors=self.card(f,"共享显示器")
        self.monitor_picker(monitors)
        self.virtual_button=self.btn(monitors,"配置已启用的虚拟屏",self.virtual_modes,FIELD)
        self.virtual_visibility()
        self.label(f,"手机可调整当前会话，最高帧率由电脑限制。",13,MUTED).pack(anchor="w",padx=17,pady=8)
    def virtual_visibility(self):
        if any(d["virtual"] for d in self.h.displays):
            self.virtual_button.pack(anchor="w",padx=14,pady=6)
        else:self.virtual_button.pack_forget()

    def virtual_modes(self):
        h=self.h
        if h.pc or h.usb_task:
            self.dialog("虚拟屏","为了保护本机设置，请先停止会话。")
            return
        ident=h.current_display().get("id")
        choices=displays.virtual_modes(ident)
        if not choices:
            self.dialog("虚拟屏","请先选择独立的虚拟屏。仅可调整驱动报告为虚拟输出的模式。")
            return
        w=self.window(self.root,fg_color=self.bg)
        w.title("当前虚拟屏");w.transient(self.root);w.grab_set()
        self.label(w,"临时更改虚拟屏分辨率与刷新率",15).pack(padx=24,pady=14)
        picker=self.option_menu(w,values=list(choices),command=lambda _:None)
        picker.set(next(iter(choices)));picker.pack(padx=20,pady=8)
        def save():
            label=picker.get()
            w.destroy()
            def confirm(_):
                if h.pc or h.usb_task:return
                try:success=displays.apply_virtual_mode(ident,label)
                except Exception:success=False
                if not success:self.dialog("未更改","此模式不可用或虚拟屏已断开。")
                h.loop.create_task(h.refresh_desktop())
            self.dialog("更改虚拟屏","确认将选中的虚拟屏调整为 "+label+"？",confirm,positive="应用")
        self.btn(w,"下一步",save).pack(padx=20,pady=12)

    def monitor_picker(self,box):
        labels=self.h.monitor_labels()
        b=self.option_menu(box,values=labels,command=lambda x:self.h.setting("monitor",self.h.monitor_labels().index(x)))
        b.set(labels[self.h.default_index()]);b.pack(anchor="w",padx=14,pady=9)
        if not hasattr(self,"pickers"):self.pickers=[]
        self.pickers.append(b)
    def check(self,box,k,t):
        var=tk.BooleanVar(value=self.h.cfg[k])
        def change():
            try:self.h.setting(k,var.get())
            except (OSError,ValueError) as e:var.set(self.h.cfg[k]);self.dialog("设置失败",str(e))
        self.switch(box,text=t,variable=var,command=change).pack(anchor="w",padx=15,pady=5)
    def security(self):
        f=self.frames["安全"];box=self.card(f,"连接与远程输入")
        self.label(box,"首次连接必须在此电脑确认",13,GREEN).pack(anchor="w",padx=15)
        for k,t in [("automatic","允许可信设备自动重连"),("lan","允许局域网连接"),("wan","允许跨网 P2P / 可选中继"),("mouse","允许远程鼠标"),("keyboard","允许远程键盘"),("audio","允许共享系统播放声音")]:self.check(box,k,t)
        box=self.card(f,"手机麦克风与本地隐私")
        self.check(box,"mic","允许手机发送麦克风音频（默认关闭）")
        self.voice_state=self.label(box,"",12,MUTED)
        self.voice_state.pack(anchor="w",padx=15,pady=4)
        self.check(box,"privacy","允许已单独授权的可信设备请求隐私屏幕")
        self.label(box,"设备页单独授权。Ctrl + Alt + F10 恢复显示，Ctrl + Alt + F11 结束共享。",12,MUTED).pack(anchor="w",padx=15)
        self.privacy_state=self.label(box,"",12,MUTED)
        self.privacy_state.pack(anchor="w",padx=15,pady=4)
        self.restore_button=self.btn(box,"恢复本地显示",self.h.privacy.restore,FIELD)
        self.restore_button.pack(anchor="w",padx=14,pady=7)
        box=self.card(f,"会话数据")
        self.check(box,"files","允许文件传输（每次需本机选择文件或保存位置）")
        clip={"关闭":"off","仅发送":"send","仅接收":"receive","双向同步":"both"}
        row=self.row(box)
        self.label(row,"文本剪贴板 · 以本机为准").pack(side="left")
        picker=self.option_menu(row,values=list(clip),command=lambda name:self.h.setting("clipboard",clip[name]))
        picker.set(next((name for name,v in clip.items() if v==self.h.cfg["clipboard"]),"关闭"))
        picker.pack(side="right")
        self.label(box,"仅同步新复制的文本。临时会话需在此重新选择权限。请勿复制密码。",12).pack(anchor="w",padx=15,pady=6)
        box=self.card(f,"授权管理");row=self.row(box)
        self.btn(row,"已授权设备",lambda:self.show("设备")).pack(side="left",padx=2)
        self.btn(row,"终止会话",lambda:self.h.stop("已停止共享"),FIELD).pack(side="left",padx=2)
        self.btn(row,"安全日志",self.h.show_log,FIELD).pack(side="left",padx=2)
        self.btn(box,"撤销全部授权",self.revoke_all,"#953744").pack(anchor="w",padx=15,pady=8)
    def revoke_all(self):
        def confirm(_):
            for i in list(self.h.trust.devices):self.h.revoke(i)
        self.dialog("撤销全部授权","立即撤销全部可信设备并停止其连接？",confirm,positive="全部撤销")
    def general(self):
        h=self.h;f=self.frames["设置"]
        box=self.card(f,"外观")
        style=self.segment(box,values=["Liquid Glass","Classic"],command=self.switch_style)
        style.set("Liquid Glass" if self.glass else "Classic");style.pack(anchor="w",padx=14,pady=(6,4))
        if self.glass:
            row=self.row(box);self.label(row,"玻璃渲染质量",13).pack(side="left")
            quality=self.option_menu(row,values=list(glass.QUALITY),command=lambda name:h.setting("glass_quality",glass.QUALITY[name]))
            quality.set(next(k for k,v in glass.QUALITY.items() if v==h.cfg["glass_quality"]))
            quality.pack(side="right")
        classic_colors={} if self.glass else dict(text_color=TEXT,selected_color=ACTIVE,
            selected_hover_color=ACTIVE,unselected_color=FIELD,unselected_hover_color=CARD)
        self.theme_picker=self.segment(box,values=list(THEMES),command=self.select_theme,
            **classic_colors)
        self.theme_picker.set(next(label for label,mode in THEMES.items() if mode==h.cfg["theme"]))
        self.theme_picker.pack(anchor="w",padx=14,pady=(4,12))
        box=self.card(f,"开发者功能")
        self.btn(box,"通过 USB 共享电脑",lambda:self.dialog("USB 控制授权",
            "在手机设置中打开 USB 控制，输入手机上的八位连接码。允许后共享屏幕，并按安全设置开放键鼠。",
            h.start_usb,"","允许本次 USB 控制")).pack(anchor="w",padx=14,pady=8)
        box=self.card(f,"后台运行")
        self.label(box,"关闭主窗口时",13,MUTED).pack(anchor="w",padx=15)
        self.close_picker=self.segment(box,values=["每次询问","最小化到托盘","直接退出"],
            command=self.save_close_choice,**classic_colors)
        self.close_picker.set(self.close_choice())
        self.close_picker.pack(anchor="w",padx=14,pady=(4,8))
        self.label(box,"最小化后继续共享，可从系统托盘重新打开。",12,MUTED).pack(anchor="w",padx=15,pady=(0,9))
        box=self.card(f,"启动与通知")
        for k,t in [("startup","登录 Windows 时启动"),("notify","显示连接通知"),("debug","写入调试事件日志")]:self.check(box,k,t)
        self.btn(box,"选择日志目录",self.choose_log,FIELD).pack(anchor="w",padx=15,pady=7)
        self.monitor_picker(self.card(f,"默认共享显示器"))
        box=self.card(f,"网络服务");self.entries={}
        for k,t in [("stun","STUN"),("mqtt","MQTT / WSS"),("turn","TURN（可选）"),("turn_user","TURN 用户"),("turn_pass","TURN 密码")]:
            row=self.row(box);self.label(row,t,13).pack(side="left")
            e=self.entry(row,fg_color=FIELD,show="•" if k=="turn_pass" else "");e.insert(0,h.cfg[k]);e.pack(side="right",fill="x",expand=True,padx=(12,0));self.entries[k]=e
        self.btn(box,"保存网络配置",self.save_network).pack(anchor="w",padx=15,pady=8)
        box=self.card(f,"高级连接 · 手动 SDP 配对")
        h.offer=self.textbox(box,height=65,fg_color=FIELD);h.offer.pack(fill="x",padx=14,pady=5)
        self.checkbox(box,text="信任此手机",variable=h.remember).pack(anchor="w",padx=15,pady=4)
        self.switch(box,text="允许该手机跨网重连",variable=h.wan).pack(anchor="w",padx=15,pady=4)
        row=self.row(box);h.grant=self.btn(row,"允许并生成答复",lambda:h.loop.create_task(h.accept()));h.grant.pack(side="left")
        self.btn(row,"复制答复",h.copy,FIELD).pack(side="left",padx=4)
        self.btn(row,"断开",lambda:h.stop("已停止共享"),FIELD).pack(side="left")
        h.answer=self.textbox(box,height=65,fg_color=FIELD);h.answer.pack(fill="x",padx=14,pady=5);h.answer.configure(state="disabled")
        c.CTkLabel(box,textvariable=h.status,wraplength=470,justify="left",text_color=MUTED).pack(anchor="w",padx=14,pady=6)
        self.label(f,"NearScreen 1.6  ·  Windows x64",12,MUTED).pack(anchor="w",padx=16,pady=10)
    def select_theme(self,label):
        self.h.setting("theme",THEMES[label])
        c.set_appearance_mode(THEMES[label])

    def choose_log(self):
        from pathlib import Path
        def apply(value):
            try:
                path=Path(value).expanduser().resolve();path.mkdir(parents=True,exist_ok=True)
                self.h.setting("logs",str(path))
            except OSError as e:self.dialog("日志目录不可用",str(e))
        self.dialog("日志目录","输入日志保存目录",apply,self.h.cfg["logs"] or str(self.h.cfg.path.parent))
    def save_network(self):
        try:self.h.network({k:e.get().strip() for k,e in self.entries.items()})
        except (ValueError,OSError) as e:
            if self.glass:
                for key,entry in self.entries.items():
                    if key in str(e).lower():entry.mark_invalid()
            self.dialog("保存失败",str(e));return
        self.dialog("网络配置","新连接使用新配置。更换 MQTT 后请重新配对。")
    def authorize(self,name,identity,code,future,guest=False):
        h=self.h
        if h.usb_task or h.pc or h.paused or self.prompt is not None:future.set_result(None);return
        self.open();w=self.window(self.root,fg_color=self.bg);self.prompt=w;w.title("访客请求临时协助" if guest else "新设备请求远程控制");w.transient(self.root);w.geometry("455x396")
        w.grab_set();w.lift()
        self.label(w,"▣  "+name,20).pack(anchor="w",padx=24,pady=(20,5))
        known=any(v.get("fingerprint")==identity for v in h.trust.devices.values())
        self.label(w,("访客协助" if guest else "已识别设备" if known else "首次连接")+"  ·  "+stamp(__import__("time").time()),13,MUTED).pack(anchor="w",padx=24)
        self.label(w,"设备指纹  "+identity[:16],13,MUTED).pack(anchor="w",padx=24)
        self.label(w,"手机核对码   "+code,20,GREEN).pack(anchor="w",padx=24,pady=8)
        self.label(w,"请求观看屏幕及控制鼠标、键盘\n文件需本地确认，剪贴板与手机麦克风受安全设置限制",14).pack(anchor="w",padx=24)
        checked=tk.BooleanVar(master=w);keep=tk.BooleanVar(master=w)
        def done(value):
            if not future.done():future.set_result(value)
        self.checkbox(w,text="已核对手机上的六位数字",variable=checked,command=lambda:allow.configure(state="normal" if checked.get() else "disabled")).pack(anchor="w",padx=24,pady=(12,4))
        if guest:self.label(w,"仅本次有效，断开后需要重新扫码授权。",13,MUTED).pack(anchor="w",padx=24,pady=4)
        else:self.checkbox(w,text="信任此设备，以后按授权策略自动重连",variable=keep).pack(anchor="w",padx=24,pady=4)
        row=self.row(w);self.btn(row,"拒绝连接",lambda:done(None),FIELD).pack(side="left")
        allow=self.btn(row,"允许本次连接",lambda:done(keep.get()) if checked.get() else None);allow.configure(state="disabled");allow.pack(side="right")
        w.protocol("WM_DELETE_WINDOW",lambda:done(None))
        def clear(_):
            if w.winfo_exists():w.destroy()
            self.prompt=None
        future.add_done_callback(clear)
    def tick(self):
        h=self.h;h.pair.tick()
        if self.root.state() in ("withdrawn","iconic"):
            self.tick_job=self.root.after(1000,self.tick)
            # Keep tray state and connection notifications current while hidden.
            self.tray_state(h.usb_live or bool(h.pc and h.pc.connectionState=="connected"))
            return
        def put(widget,**kw):
            if self.cache.get(widget)!=kw:
                widget.configure(**kw);self.cache[widget]=kw
        if self.glass:
            level=self.material_level()
            if self.root.glass_level!=level:
                self.root.glass_level=level
                controls.refresh_materials(self.area)
            self.nav_canvas.refresh();self.hero.refresh()
        theme=c.get_appearance_mode()
        if theme!=getattr(self,"qr_theme",None):
            self.qr_theme=theme
            glass.title_bar(self.root,self.glass,theme=="Dark")
            index=int(theme=="Dark")
            self.qimage.configure(bg="white" if self.glass else CARD[index],fg="#40516B" if self.glass else MUTED[index])
        live=h.usb_live or bool(h.pc and h.pc.connectionState=="connected")
        voice=h.voice.state()
        state="静音" if voice["muted"] else "接收中" if voice["enabled"] else "关闭"
        device=voice["device"] or ("未检测到配对的虚拟音频线，仅可诊断电平" if live and not h.usb_live else "连接后检测虚拟音频线")
        put(self.voice_state,text=f"麦克风{state}  ·  {voice['level']}%  ·  "+device)
        private=h.privacy.state()
        privacy_status="隐私屏幕已开启" if private["active"] else "正在验证画面" if private["pending"] else "关闭  ·  "+(private["reason"] or "已授权")
        mon=h.monitor_labels()[h.displays.index(h.current_display())+1] if h.displays else "无显示器"
        put(self.privacy_state,text=privacy_status+"  ·  "+mon)
        put(self.restore_button,state="normal" if private["active"] or private["pending"] else "disabled")
        hdr=h.current_display().get("hdr",{})
        info=h.ext.color.state() if live and h.ext and h.ext.color else None
        source="系统 HDR 已开启" if hdr.get("active") else "系统 HDR 已关闭" if hdr.get("supported") else "当前屏幕未报告 HDR"
        output=(info["color"]+f" {info['depth']} bit · "+(info["reason"] or ("已确认" if info["confirmed"] else "等待终端确认" if info["depth"]==10 else "兼容输出"))) if info else "SDR 8 bit" if live else "进入全屏后协商 HDR"
        put(self.color_label,text=source+" · "+output)
        put(self.decoder_label,text=("编码 "+h.metric_values[-1]+"  ·  解码 "+(h.decoder_info or "N/A")) if live else "连接后根据两端能力协商，无法硬编时使用兼容编码。")
        mode="已暂停" if h.paused else "已连接" if live else "正在连接" if h.usb_task else "正在配对" if h.pc or h.pair.state in ("等待电脑授权","正在协商") else h.idle_state
        color={"已连接":GREEN,"等待连接":GREEN,"正在配对":("#294F95","#A4BCFF"),"连接异常":YELLOW}.get(mode,MUTED)
        put(self.badge,text=("●  " if self.glass else "")+mode,text_color=color)
        import time
        secs=max(0,int(h.pair.deadline-time.monotonic()+.99)) if h.pair.id else 0
        countdown=h.pair.state+(f"   ·   {secs} 秒" if secs else "")
        if self.glass:
            if self.cache.get("count")!=countdown:
                self.hero.itemconfigure(self.hero.count,text=countdown);self.cache["count"]=countdown
        else:put(self.count,text=countdown)
        if not h.pair.id and getattr(self,"image",None):
            self.qimage.configure(image="",text=h.pair.state);self.image=self.qr_bitmap=self.qr_size=None
        elapsed=int(time.monotonic()-h.started) if live and h.started else 0
        elapsed_label=f"{elapsed//3600:02}:{elapsed//60%60:02}:{elapsed%60:02}"
        path=h.route() or "N/A"
        color_status="SDR · 8 bit"
        if info and info["mode"]=="PQ":
            color_status="HDR · 10 bit · BT.2020 PQ"+(" · 终端已呈现" if info["confirmed"] else " · 等待确认")
            if info["ackMs"] is not None:color_status+=f" · 确认 {info['ackMs']} ms"
        elif info and info["mode"]=="mapped":color_status="SDR · 8 bit · BT.709 · 色调映射"
        if self.glass:
            put(self.performance_title,text="连接性能"+("    "+color_status if live else ""))
            values=(mode,mon,path,h.peer_name or "未连接设备",elapsed_label if live else "—","已授权" if live else "无活动授权")
            for widget,value in zip(self.session_fields,values):put(widget,text=value)
            for widget,value in zip(self.metric_values,h.metric_values):put(widget,text=value)
        else:
            put(self.session,text=f"{mode}   ·   {mon}   ·   {path}\n{h.peer_name or '未连接设备'}   ·   {elapsed_label}   ·   "+("已授权" if live else "无活动授权"))
            put(self.metrics,text=h.metrics+("\n"+color_status if live else ""))
        put(self.stop_btn,state="normal" if live else "disabled")
        lan="LAN 就绪" if h.trust.tcp and h.cfg["lan"] else "LAN 未监听"
        cloud="MQTT 在线" if h.trust.client and h.trust.client.is_connected() else "MQTT 未连接"
        protection="已暂停控制" if h.paused else "授权保护已启用"
        if self.glass:
            states=(("运行中",GREEN),(lan,GREEN if lan=="LAN 就绪" else MUTED),
                    (cloud,GREEN if cloud=="MQTT 在线" else MUTED),(f"已连接 {int(live)} 台",glass.MUTED),
                    (protection,YELLOW if h.paused else glass.MUTED))
            for widget,(text,color) in zip(self.footer_parts,states):put(widget,text="•  "+text,text_color=color)
        else:
            put(self.footer,text=f"   运行中    ·    {lan} / {cloud}    ·    已连接 {int(live)} 台    ·    "+protection)
        self.tray_state(live)
        self.tick_job=self.root.after(500,self.tick)

    def tray_state(self,live):
        h=self.h
        if live!=self.last_live:
            self.last_live=live
            if self.tray:self.tray.icon=icon(live)
            if self.selected=="设备":self.devices()
            if live and self.tray and h.cfg["notify"]:
                try:self.tray.notify(h.peer_name or "Android","NearScreen 已连接")
                except OSError:pass
    def open(self):
        self.root.deiconify();self.root.lift()
    def close_choice(self):
        if self.h.cfg["ask_on_close"]:return "每次询问"
        return "最小化到托盘" if self.h.cfg["tray"] else "直接退出"

    def save_close_choice(self,choice):
        cfg=self.h.cfg
        previous=cfg["ask_on_close"],cfg["tray"]
        cfg["ask_on_close"]=choice=="每次询问"
        if not cfg["ask_on_close"]:cfg["tray"]=choice=="最小化到托盘"
        try:
            cfg.save()
        except OSError as error:
            cfg["ask_on_close"],cfg["tray"]=previous
            self.close_picker.set(self.close_choice())
            self.dialog("无法保存关闭方式",str(error))
            return False
        self.close_picker.set(choice)
        return True

    def finish_close(self,to_tray):
        if to_tray:
            if not self.tray:self.start_tray()
            self.root.withdraw()
        else:
            self.h.quit()

    def close_window(self):
        self.h.privacy.restore("关闭窗口")
        if self.close_prompt and self.close_prompt.winfo_exists():
            self.close_prompt.lift()
            return
        if not self.h.cfg["ask_on_close"]:
            self.finish_close(self.h.cfg["tray"])
            return
        w=self.window(self.root,fg_color=self.bg)
        self.close_prompt=w
        w.withdraw();w.title("关闭 NearScreen");w.transient(self.root);w.resizable(False,False)
        self.label(w,"关闭后如何运行？",19).pack(anchor="w",padx=20,pady=(16,6))
        self.label(w,"最小化到托盘会继续共享，直接退出会断开当前连接。",13,MUTED).pack(anchor="w",padx=20)
        remember=tk.BooleanVar(master=w,value=False)
        def dismiss():
            self.close_prompt=None
            w.destroy()
        def choose(to_tray):
            persist=remember.get()
            dismiss()
            if persist and not self.save_close_choice("最小化到托盘" if to_tray else "直接退出"):return
            self.finish_close(to_tray)
        row=self.row(w)
        self.btn(row,"最小化到托盘",lambda:choose(True)).pack(side="left",padx=4,pady=6)
        self.btn(row,"直接退出应用",lambda:choose(False),FIELD).pack(side="left",padx=4,pady=6)
        self.checkbox(w,text="不再提示",variable=remember).pack(anchor="w",padx=20,pady=(0,15))
        w.protocol("WM_DELETE_WINDOW",dismiss)
        w.bind("<Escape>",lambda _:dismiss())
        w.update_idletasks()
        x=self.root.winfo_rootx()+(self.root.winfo_width()-w.winfo_reqwidth())//2
        y=self.root.winfo_rooty()+(self.root.winfo_height()-w.winfo_reqheight())//2
        w.geometry(f"{x:+d}{y:+d}")
        w.deiconify();w.lift();w.grab_set()

    def tray_menu(self):
        if self.h.closing:return
        prior=getattr(self,"tray_popup",None)
        if prior and prior.winfo_exists():prior.close()
        status="共享中 · 1 台设备" if self.last_live else "空闲 · 0 台设备"
        actions={"打开 NearScreen":self.open,status:None,"断开所有设备":lambda:self.h.stop("已停止共享"),
                 ("恢复远程控制" if self.h.paused else "暂停远程控制"):self.h.toggle_pause,
                 "退出 NearScreen":self.h.quit}
        self.tray_popup=controls.Menu(self.root,list(actions),None,lambda name:actions[name](),self.root,disabled=(status,))
        self.tray_popup.show(*self.root.winfo_pointerxy(),round(190*self.area._get_widget_scaling()))

    def start_tray(self):
        M=pystray.MenuItem;h=self.h
        def action(fn):return lambda tray,item:h.loop.call_soon_threadsafe(fn)
        menu=pystray.Menu(M("打开 NearScreen",action(self.open),default=True),
          M(lambda _:("共享中 · 1 台设备" if self.last_live else "空闲 · 0 台设备"),None,enabled=False),
          M("断开所有设备",action(lambda:h.stop("已停止共享"))),
          M(lambda _:("恢复远程控制" if h.paused else "暂停远程控制"),action(h.toggle_pause)),
          M("退出 NearScreen",action(h.quit)))
        self.tray=controls.TrayIcon("NearScreen",icon(),"NearScreen 1.6",menu,ui=self);self.tray.run_detached()

