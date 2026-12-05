import asyncio
import datetime as dt
import tkinter as tk
from pathlib import Path

import customtkinter as c
from PIL import Image,ImageDraw
import qrcode
import pystray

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
        c.set_appearance_mode(h.cfg["theme"])
        r=self.root;r.title("NearScreen 1.4  ·  Windows 共享端");r.geometry("960x680");r.minsize(800,560)
        from PIL import ImageTk
        self.win_icon=ImageTk.PhotoImage(icon());r.iconphoto(True,self.win_icon)
        r.configure(fg_color=BG);r.grid_columnconfigure(1,weight=1);r.grid_rowconfigure(0,weight=1)
        sidebar=c.CTkFrame(r,width=148,fg_color=NAV,corner_radius=0);sidebar.grid(row=0,column=0,sticky="nsew")
        sidebar.grid_propagate(False);sidebar.grid_columnconfigure(0,weight=1)
        c.CTkLabel(sidebar,text="NearScreen",font=("Segoe UI",21,"bold")).grid(row=0,column=0,pady=(26,0))
        c.CTkLabel(sidebar,text="1.4  /  Windows 共享端",text_color=MUTED,font=("Microsoft YaHei UI",11)).grid(row=1,column=0,pady=(0,23))
        for n,(name,glyph) in enumerate(PAGES.items(),2):
            b=c.CTkButton(sidebar,text=glyph+"    "+name,anchor="w",width=108,height=39,text_color=TEXT,fg_color="transparent",hover_color=ACTIVE,command=lambda k=name:self.show(k))
            b.grid(row=n,column=0,padx=10,pady=3,sticky="ew");self.nav[name]=b
        self.area=c.CTkFrame(r,fg_color=BG);self.area.grid(row=0,column=1,sticky="nsew")
        self.footer=c.CTkLabel(r,text="",fg_color=NAV,text_color=MUTED,anchor="w",height=28)
        self.footer.grid(row=1,column=0,columnspan=2,sticky="ew")
        for name,title in zip(PAGES,["远程连接","可信设备管理","共享画质","安全与权限","通用设置"]):
            f=c.CTkScrollableFrame(self.area,fg_color=BG,corner_radius=0)
            self.frames[name]=f
            top=c.CTkFrame(f,fg_color="transparent");top.pack(fill="x",padx=13,pady=(11,9))
            self.label(top,title,22).pack(side="left")
            if name=="首页":
                self.badge=self.label(top,"等待连接",14,GREEN);self.badge.pack(side="right")
        self.home();self.device_page();self.quality();self.security();self.general()
        self.show("首页");self.tick()
        r.protocol("WM_DELETE_WINDOW",self.close_window)

    def label(self,p,text,size=14,color=TEXT):
        return c.CTkLabel(p,text=text,text_color=color,font=("Microsoft YaHei UI",size),anchor="w",justify="left")
    def card(self,p,title):
        box=c.CTkFrame(p,fg_color=CARD,corner_radius=13);box.pack(fill="x",padx=12,pady=5)
        self.label(box,title,16).pack(anchor="w",padx=15,pady=(9,3))
        return box
    def btn(self,p,text,command,color=BLUE):
        return c.CTkButton(p,text=text,width=88,height=30,fg_color=color,text_color=TEXT if color==FIELD else "#FFFFFF",hover_color=ACTIVE if color==FIELD else "#324E87",command=command)
    def row(self,p):
        f=c.CTkFrame(p,fg_color="transparent");f.pack(fill="x",padx=14,pady=5);return f
    def show(self,name):
        if self.selected:self.frames[self.selected].pack_forget()
        self.frames[name].pack(fill="both",expand=True);self.selected=name
        for k,b in self.nav.items():b.configure(fg_color=ACTIVE if k==name else "transparent")
        if name=="设备":self.devices()
    def home(self):
        f=self.frames["首页"];box=self.card(f,"扫描二维码连接电脑")
        line=self.row(box);self.qimage=tk.Label(line,text="",bg=CARD[0],fg=MUTED[0],bd=0);self.qimage.pack(side="left",padx=(0,18),pady=(0,4))
        info=c.CTkFrame(line,fg_color="transparent");info.pack(side="left",fill="both",expand=True)
        self.label(info,"一次性安全配对",16).pack(anchor="w",pady=(26,2))
        self.count=self.label(info,"生成中",13,MUTED);self.count.pack(anchor="w")
        self.btn(info,"重新生成二维码",self.h.generate).pack(anchor="w",pady=11)
        box=self.card(f,"共享状态");self.session=self.label(box,"",13,MUTED);self.session.pack(anchor="w",padx=15)
        self.stop_btn=self.btn(box,"停止共享",lambda:self.h.stop("已停止共享"),"#953744");self.stop_btn.pack(anchor="w",padx=15,pady=(4,9))
        box=self.card(f,"连接性能");self.metrics=self.label(box,"N/A",13,MUTED);self.metrics.pack(anchor="w",padx=15,pady=(0,10))
    async def draw_qr(self,data,epoch):
        def build():
            qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L,box_size=5,border=4)
            qr.add_data(data);qr.make(fit=True);return qr.make_image().convert("RGB")
        image=await asyncio.to_thread(build)
        if epoch!=self.qr_epoch:return
        from PIL import ImageTk
        modules=image.width//5
        size=modules*max(3,round(200*self.root.winfo_fpixels("1i")/96/modules))
        self.image=ImageTk.PhotoImage(image.resize((size,size),Image.Resampling.NEAREST),master=self.root)
        self.qimage.configure(image=self.image,text="")
    def new_qr(self,data):
        self.qr_epoch+=1;self.h.loop.create_task(self.draw_qr(data,self.qr_epoch))
    def device_page(self):
        self.cards=c.CTkFrame(self.frames["设备"],fg_color="transparent");self.cards.pack(fill="x")
    def devices(self):
        for w in self.cards.winfo_children():w.destroy()
        h=self.h
        if not h.trust.devices:self.label(self.cards,"暂无可信设备",15,MUTED).pack(anchor="w",padx=16)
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
        w=c.CTkToplevel(self.root,fg_color=BG);w.title(title);w.transient(self.root);w.grab_set()
        self.label(w,text,14).pack(anchor="w",padx=20,pady=14)
        entry=None
        if initial is not None:
            entry=c.CTkEntry(w,width=300);entry.insert(0,initial);entry.pack(padx=18,pady=4);entry.focus()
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
        self.dialog("已授权权限","、".join(bits)+"\n同时受全局安全设置限制。")
    def edit_device(self,i):
        w=c.CTkToplevel(self.root,fg_color=BG);w.title("修改设备授权");w.transient(self.root);w.grab_set()
        d=self.h.trust.devices[i];vs={}
        for k,t in [("auto","可信自动重连"),("cloud","允许跨网重连"),("mouse","鼠标"),("keyboard","键盘")]:
            v=tk.BooleanVar(master=w,value=d.get(k,True));vs[k]=v;c.CTkCheckBox(w,text=t,variable=v).pack(anchor="w",padx=20,pady=7)
        def save():
            if i in self.h.trust.devices:self.h.change_device(i,{k:v.get() for k,v in vs.items()})
            w.destroy()
        self.btn(w,"保存",save).pack(pady=12)
    def revoke(self,i):
        self.dialog("撤销信任","撤销该设备的重连凭据并断开其会话？",lambda _:self.h.revoke(i) if i in self.h.trust.devices else None,positive="撤销")
    def quality(self):
        h=self.h;f=self.frames["画质"];box=self.card(f,"默认画质")
        self.quality_var=tk.StringVar(value=h.cfg["quality"])
        choices=["360p","720p","1080p","2K","4K","原画"]
        if self.quality_var.get()=="native":self.quality_var.set("原画")
        c.CTkSegmentedButton(box,values=choices,variable=self.quality_var,command=lambda x:h.setting("quality","native" if x=="原画" else x)).pack(fill="x",padx=14,pady=8)
        for k,t in [("fps","默认帧率"),("cap","最高帧率")]:
            row=self.row(box);self.label(row,t).pack(side="left")
            b=c.CTkOptionMenu(row,values=["30","60","90","120","240"],command=lambda x,key=k:h.setting(key,int(x)));b.set(str(h.cfg[k]));b.pack(side="right")
        self.label(box,"跨网 P2P 超过 60 FPS 时自动调整分辨率以保持流畅。原画保留屏幕分辨率。",12,MUTED).pack(anchor="w",padx=14,pady=6)
        self.monitor_picker(self.card(f,"共享显示器"))
        self.label(f,"手机可调整当前会话，最高帧率由电脑限制。",13,MUTED).pack(anchor="w",padx=17,pady=8)
    def monitor_picker(self,box):
        labels=self.h.monitor_labels()
        b=c.CTkOptionMenu(box,values=labels,command=lambda x:self.h.setting("monitor",labels.index(x)))
        b.set(labels[min(self.h.cfg["monitor"],len(labels)-1)]);b.pack(anchor="w",padx=14,pady=9)
        if not hasattr(self,"pickers"):self.pickers=[]
        self.pickers.append(b)
    def check(self,box,k,t):
        var=tk.BooleanVar(value=self.h.cfg[k])
        def change():
            try:self.h.setting(k,var.get())
            except (OSError,ValueError) as e:var.set(self.h.cfg[k]);self.dialog("设置失败",str(e))
        c.CTkCheckBox(box,text=t,variable=var,command=change).pack(anchor="w",padx=15,pady=5)
    def security(self):
        f=self.frames["安全"];box=self.card(f,"连接与远程输入")
        self.label(box,"首次连接必须在此电脑确认",13,GREEN).pack(anchor="w",padx=15)
        for k,t in [("automatic","允许可信设备自动重连"),("lan","允许局域网连接"),("wan","允许跨网 P2P / 可选中继"),("mouse","允许远程鼠标"),("keyboard","允许远程键盘"),("audio","允许共享系统播放声音")]:self.check(box,k,t)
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
        self.theme_picker=c.CTkSegmentedButton(box,values=list(THEMES),command=self.select_theme,
            text_color=TEXT,selected_color=ACTIVE,selected_hover_color=ACTIVE,
            unselected_color=FIELD,unselected_hover_color=CARD)
        self.theme_picker.set(next(label for label,mode in THEMES.items() if mode==h.cfg["theme"]))
        self.theme_picker.pack(anchor="w",padx=14,pady=(4,12))
        box=self.card(f,"开发者功能")
        self.btn(box,"通过 USB 共享电脑",lambda:self.dialog("USB 控制授权",
            "在手机设置中打开 USB 控制，输入手机上的八位连接码。允许后共享屏幕，并按安全设置开放键鼠。",
            h.start_usb,"","允许本次 USB 控制")).pack(anchor="w",padx=14,pady=8)
        box=self.card(f,"后台运行")
        self.label(box,"关闭主窗口时",13,MUTED).pack(anchor="w",padx=15)
        self.close_picker=c.CTkSegmentedButton(box,values=["每次询问","最小化到托盘","直接退出"],
            command=self.save_close_choice,text_color=TEXT,selected_color=ACTIVE,selected_hover_color=ACTIVE,
            unselected_color=FIELD,unselected_hover_color=CARD)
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
            e=c.CTkEntry(row,fg_color=FIELD,show="•" if k=="turn_pass" else "");e.insert(0,h.cfg[k]);e.pack(side="right",fill="x",expand=True,padx=(12,0));self.entries[k]=e
        self.btn(box,"保存网络配置",self.save_network).pack(anchor="w",padx=15,pady=8)
        box=self.card(f,"高级连接 · 手动 SDP 配对")
        h.offer=c.CTkTextbox(box,height=65,fg_color=FIELD);h.offer.pack(fill="x",padx=14,pady=5)
        c.CTkCheckBox(box,text="信任此手机",variable=h.remember).pack(anchor="w",padx=15,pady=4)
        c.CTkCheckBox(box,text="允许该手机跨网重连",variable=h.wan).pack(anchor="w",padx=15,pady=4)
        row=self.row(box);h.grant=self.btn(row,"允许并生成答复",lambda:h.loop.create_task(h.accept()));h.grant.pack(side="left")
        self.btn(row,"复制答复",h.copy,FIELD).pack(side="left",padx=4)
        self.btn(row,"断开",lambda:h.stop("已停止共享"),FIELD).pack(side="left")
        h.answer=c.CTkTextbox(box,height=65,fg_color=FIELD);h.answer.pack(fill="x",padx=14,pady=5);h.answer.configure(state="disabled")
        c.CTkLabel(box,textvariable=h.status,wraplength=470,justify="left",text_color=MUTED).pack(anchor="w",padx=14,pady=6)
        self.label(f,"NearScreen 1.4  ·  Windows x64",12,MUTED).pack(anchor="w",padx=16,pady=10)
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
        except (ValueError,OSError) as e:self.dialog("保存失败",str(e));return
        self.dialog("网络配置","新连接使用新配置。更换 MQTT 后请重新配对。")
    def authorize(self,name,identity,code,future,guest=False):
        h=self.h
        if h.usb_task or h.pc or h.paused or self.prompt is not None:future.set_result(None);return
        self.open();w=c.CTkToplevel(self.root,fg_color=BG);self.prompt=w;w.title("访客请求临时协助" if guest else "新设备请求远程控制");w.transient(self.root);w.geometry("455x365")
        w.grab_set();w.lift()
        self.label(w,"▣  "+name,20).pack(anchor="w",padx=24,pady=(20,5))
        known=any(v.get("fingerprint")==identity for v in h.trust.devices.values())
        self.label(w,("访客协助" if guest else "已识别设备" if known else "首次连接")+"  ·  "+stamp(__import__("time").time()),13,MUTED).pack(anchor="w",padx=24)
        self.label(w,"设备指纹  "+identity[:16],13,MUTED).pack(anchor="w",padx=24)
        self.label(w,"手机核对码   "+code,20,GREEN).pack(anchor="w",padx=24,pady=8)
        self.label(w,"请求观看屏幕及控制鼠标、键盘",14).pack(anchor="w",padx=24)
        checked=tk.BooleanVar(master=w);keep=tk.BooleanVar(master=w)
        def done(value):
            if not future.done():future.set_result(value)
        c.CTkCheckBox(w,text="已核对手机上的六位数字",variable=checked,command=lambda:allow.configure(state="normal" if checked.get() else "disabled")).pack(anchor="w",padx=24,pady=(12,4))
        if guest:self.label(w,"仅本次有效，断开后需要重新扫码授权。",13,MUTED).pack(anchor="w",padx=24,pady=4)
        else:c.CTkCheckBox(w,text="信任此设备，以后按授权策略自动重连",variable=keep).pack(anchor="w",padx=24,pady=4)
        row=self.row(w);self.btn(row,"拒绝连接",lambda:done(None),FIELD).pack(side="left")
        allow=self.btn(row,"允许本次连接",lambda:done(keep.get()) if checked.get() else None);allow.configure(state="disabled");allow.pack(side="right")
        w.protocol("WM_DELETE_WINDOW",lambda:done(None))
        def clear(_):
            if w.winfo_exists():w.destroy()
            self.prompt=None
        future.add_done_callback(clear)
    def tick(self):
        h=self.h;h.pair.tick()
        theme=c.get_appearance_mode()
        if theme!=getattr(self,"qr_theme",None):
            self.qr_theme=theme
            index=int(theme=="Dark")
            self.qimage.configure(bg=CARD[index],fg=MUTED[index])
        live=h.usb_live or bool(h.pc and h.pc.connectionState=="connected")
        mode="已暂停" if h.paused else "已连接" if live else "正在配对" if h.pc or h.pair.state in ("等待电脑授权","正在协商") else h.idle_state
        color={"已连接":GREEN,"等待连接":GREEN,"正在配对":("#294F95","#A4BCFF"),"连接异常":YELLOW}.get(mode,MUTED)
        self.badge.configure(text=mode,text_color=color)
        import time
        secs=max(0,int(h.pair.deadline-time.monotonic()+.99)) if h.pair.id else 0
        self.count.configure(text=h.pair.state+(f"   ·   {secs} 秒" if secs else ""))
        if not h.pair.id and getattr(self,"image",None):
            self.qimage.configure(image="",text=h.pair.state);self.image=None
        elapsed=int(time.monotonic()-h.started) if live and h.started else 0
        mon=h.monitor_labels()[min(h.cfg["monitor"],len(h.monitor_labels())-1)]
        self.session.configure(text=f"{mode}   ·   {mon}   ·   {h.route() or 'N/A'}\n{h.peer_name or '未连接设备'}   ·   {elapsed//60:02}:{elapsed%60:02}   ·   "+("已授权" if live else "无活动授权"))
        self.metrics.configure(text=h.metrics)
        self.stop_btn.configure(state="normal" if live else "disabled")
        lan="LAN 就绪" if h.trust.tcp and h.cfg["lan"] else "LAN 未监听"
        cloud="MQTT 在线" if h.trust.client and h.trust.client.is_connected() else "MQTT 未连接"
        self.footer.configure(text=f"   运行中    ·    {lan} / {cloud}    ·    已连接 {int(live)} 台    ·    "+("已暂停控制" if h.paused else "授权保护已启用"))
        if live!=self.last_live:
            self.last_live=live
            if self.tray:self.tray.icon=icon(live)
            if self.selected=="设备":self.devices()
            if live and self.tray and h.cfg["notify"]:
                try:self.tray.notify(h.peer_name or "Android","NearScreen 已连接")
                except OSError:pass
        self.tick_job=self.root.after(500,self.tick)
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
        if self.close_prompt and self.close_prompt.winfo_exists():
            self.close_prompt.lift()
            return
        if not self.h.cfg["ask_on_close"]:
            self.finish_close(self.h.cfg["tray"])
            return
        w=c.CTkToplevel(self.root,fg_color=BG)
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
        c.CTkCheckBox(w,text="不再提示",variable=remember).pack(anchor="w",padx=20,pady=(0,15))
        w.protocol("WM_DELETE_WINDOW",dismiss)
        w.bind("<Escape>",lambda _:dismiss())
        w.update_idletasks()
        x=self.root.winfo_rootx()+(self.root.winfo_width()-w.winfo_reqwidth())//2
        y=self.root.winfo_rooty()+(self.root.winfo_height()-w.winfo_reqheight())//2
        w.geometry(f"{x:+d}{y:+d}")
        w.deiconify();w.lift();w.grab_set()

    def start_tray(self):
        M=pystray.MenuItem;h=self.h
        def action(fn):return lambda tray,item:h.loop.call_soon_threadsafe(fn)
        menu=pystray.Menu(M("打开 NearScreen",action(self.open),default=True),
          M(lambda _:("共享中 · 1 台设备" if self.last_live else "空闲 · 0 台设备"),None,enabled=False),
          M("断开所有设备",action(lambda:h.stop("已停止共享"))),
          M(lambda _:("恢复远程控制" if h.paused else "暂停远程控制"),action(h.toggle_pause)),
          M("退出 NearScreen",action(h.quit)))
        self.tray=pystray.Icon("NearScreen",icon(),"NearScreen 1.4",menu);self.tray.run_detached()

