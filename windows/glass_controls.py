"""Desktop glass controls; scrolling coordinates are physical Tk pixels."""
import ctypes
from ctypes import wintypes
import time
import tkinter as tk
import customtkinter as c
import pystray
from glass_dashboard import BG, CARD, EDGE, INK, MUTED, ACCENT, tone
from glass_material import T, layer, material, plate, draw_field

FIELD=T.field
FOCUS=T.focus
GLEAM=("#FFFFFF", "#9BB4D9")


class Card(c.CTkFrame):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._canvas.bind("<Configure>",lambda e:self._draw())

    def _draw(self,*args,**kw):
        self._canvas.configure(bg=self._apply_appearance_mode(self._bg_color))
        size=self.winfo_width(),self.winfo_height()
        if min(size)>8:layer(self,plate(self,"card",size))


class Scrollbar(c.CTkScrollbar):
    def _draw(self,*args,**kw):
        super()._draw(*args,**kw)
        self._canvas.delete("glint")
        a,b=self._get_scrollbar_values_for_minimum_pixel_size()
        h=self._apply_widget_scaling(self._current_height)
        x=self._apply_widget_scaling(self._current_width)*.42
        if (b-a)*h>14:
            self._canvas.create_line(x,a*h+6,x,b*h-6,fill=tone(GLEAM),tags="glint",state="disabled")


class Control(c.CTkFrame):
    """CustomTkinter owns DPI and theme tracking. A single canvas owns every pixel and hit target."""
    def __init__(self,parent,width,height,command,*,text="",state="normal"):
        self.command=command
        self.text=text
        self.state=state
        self.hover=None
        self.pressed=None
        self.animations={}
        self.heat=0
        super().__init__(parent,width=width,height=height,fg_color="transparent",corner_radius=0)
        cv=self._canvas
        cv.configure(takefocus=int(state!="disabled"),cursor="hand2" if state!="disabled" else "arrow")
        cv.bind("<Configure>",self.paint)
        cv.bind("<Map>",self.paint)
        cv.bind("<Motion>",self.motion)
        cv.bind("<Leave>",self.leave)
        cv.bind("<ButtonPress-1>",self.press)
        cv.bind("<ButtonRelease-1>",self.release)
        cv.bind("<FocusIn>",self.paint)
        cv.bind("<FocusOut>",self.paint)
        for seq in ("<Return>","<space>"):
            cv.bind(seq,self.activate)
        self.paint()

    def _draw(self,*args,**kw):
        self._canvas.configure(bg=self._apply_appearance_mode(self._bg_color))
        self.paint()

    @property
    def scale(self):
        return self._get_widget_scaling()

    @property
    def focused(self):
        return self._canvas.focus_get()==self._canvas

    def cget(self,key):
        if key=="state":return self.state
        if key=="text":return self.text
        if key=="command":return self.command
        return super().cget(key)

    def configure(self,**kw):
        if "state" in kw:
            self.state=kw.pop("state")
            enabled=self.state!="disabled"
            self._canvas.configure(takefocus=int(enabled),cursor="hand2" if enabled else "arrow")
            if not enabled:self.pressed=self.hover=None
        if "text" in kw:self.text=kw.pop("text")
        super().configure(**kw)
        self.paint()

    def animate(self,key,start,end,update,spring=False):
        job=self.animations.pop(key,None)
        if job:self.after_cancel(job)
        begin=time.monotonic()
        immediate=not self.winfo_ismapped() or material(self)=="off" or start==end
        def advance():
            self.animations.pop(key,None)
            t=1 if immediate or not self.winfo_ismapped() else min(1,(time.monotonic()-begin)/T.duration)
            ease=1+(t-1)**2*(1.55*t-1) if spring else 1-(1-t)**3
            update(start+(end-start)*ease)
            if t<1:self.animations[key]=self.after(16,advance)
        advance()

    def hit(self,event):
        cv=self._canvas
        if 0<=event.x<cv.winfo_width() and 0<=event.y<cv.winfo_height():return 0
        return None

    def motion(self,event):
        if self.state=="disabled":return
        index=self.hit(event)
        if self.hover!=index:
            self.hover=index
            self.animate("hover",self.heat,5,self.warm)
            self.paint()

    def warm(self,amount):
        heat=round(amount)
        if self.heat!=heat:
            self.heat=heat
            self.paint()

    def leave(self,event):
        self.hover=None
        self.animate("hover",self.heat,0,self.warm)
        self.paint()

    def press(self,event):
        if self.state=="disabled":return
        self._canvas.focus_set()
        self.pressed=self.hit(event)
        self.paint()

    def release(self,event):
        index=self.pressed
        self.pressed=None
        self.paint()
        if index is not None and index==self.hit(event) and self.state!="disabled":
            self.invoke(index)

    def activate(self,event):
        if self.state!="disabled":self.invoke()
        return "break"

    def invoke(self,index=0):
        if self.state!="disabled" and self.command:return self.command()

    def paint(self,event=None):
        cv=self._canvas
        if not cv.winfo_exists():return
        w,h=cv.winfo_width(),cv.winfo_height()
        if min(w,h)<10:return
        cv.delete("ink")
        self.render(w,h)

    def caption(self,x,y,text,color,anchor="center",bold=False):
        self._canvas.create_text(x,y,text=text,fill=tone(T.disabled) if self.state=="disabled" else color,
            anchor=anchor,font=(T.font,-round(T.type_size*self.scale),"bold" if bold else "normal"),tags="ink")

    def destroy(self):
        for job in self.animations.values():self.after_cancel(job)
        self.animations.clear()
        super().destroy()


class Button(Control):
    def __init__(self,parent,text,command,role="primary",width=88,**kw):
        self.role=role
        width=max(width,sum(14 if ord(ch)>127 else 8 for ch in text)+2*T.padding)
        super().__init__(parent,width,T.height,command,text=text,**kw)

    def render(self,w,h):
        role=self.role
        if self.state=="disabled" and role!="danger":role="secondary"
        pad=max(1,round(self.scale*(2 if self.pressed is not None else 1)))
        graphic=plate(self,role,(w-2*pad,h-2*pad),focus=self.focused,
                      intensity=self.heat,pressed=self.pressed is not None)
        underlay=getattr(self.master,"scene",None)
        if underlay is not None:
            x,y=self.winfo_x(),self.winfo_y()
            sample=underlay.crop((x,y,x+w,y+h))
            sample.paste(graphic,(pad,pad),graphic)
            layer(self,sample)
        else:
            layer(self,graphic,pad,pad)
        color="white" if role=="primary" else tone(T.danger if role=="danger" else T.ink)
        self.caption(w/2,h/2+int(self.pressed is not None),self.text,color,bold=role=="primary")


class Switch(Control):
    def __init__(self,parent,text,variable,command=None):
        self.variable=variable
        self.pos=float(variable.get())
        width=70+sum(14 if ord(ch)>127 else 8 for ch in text)
        super().__init__(parent,width,30,command,text=text)
        self.trace=variable.trace_add("write",self.changed)

    def get(self):return self.variable.get()

    def changed(self,*_):
        self.animate("value",self.pos,float(self.get()),self.slide,True)

    def slide(self,value):
        self.pos=value
        self.paint()

    def toggle(self,event=None):
        if self.state=="disabled":return
        self.variable.set(not self.get())
        if self.command:self.command()

    def invoke(self,index=0):self.toggle()

    def render(self,w,h):
        s=self.scale
        width,height=round(48*s),round(26*s)
        y=(h-height)//2
        track=plate(self,"on" if self.get() else "off",(width,height),focus=self.focused,
                    intensity=self.heat,pressed=self.pressed is not None)
        layer(self,track,0,y)
        diameter=round((20 if self.pressed is None else 18)*s)
        thumb=plate(self,"thumb",(diameter,diameter))
        x=round((width-diameter)/2+(self.pos-.5)*(width-height))
        layer(self,thumb,x,(h-diameter)//2,"thumb")
        self.caption(width+11*s,h/2,self.text,tone(T.ink),"w")

    def destroy(self):
        self.variable.trace_remove("write",self.trace)
        super().destroy()


class Checkbox(Switch):
    """Explicit consent uses a checkmark and never changes on focus alone."""
    def render(self,w,h):
        d=round(22*self.scale)
        layer(self,plate(self,"on" if self.get() else "secondary",(d,d),focus=self.focused,
                         intensity=self.heat,pressed=self.pressed is not None),0,(h-d)//2)
        if self.get():
            self._canvas.create_line(.25*d,h/2,.44*d,h/2+.17*d,.76*d,h/2-.19*d,
                                     width=2*self.scale,capstyle="round",fill="white",tags="ink")
        self.caption(d+10*self.scale,h/2,self.text,tone(T.ink),"w")


class Segments(Control):
    def __init__(self,parent,values,command,variable=None):
        self.values=values
        self.variable=variable
        self.value=variable.get() if variable else values[0]
        self.pos=float(values.index(self.value))
        cell=max(83,max(sum(14 if ord(ch)>127 else 8 for ch in v) for v in values)+32)
        super().__init__(parent,cell*len(values),T.segment,command)
        self.cv=self._canvas
        for key,direction in (("Left",-1),("Right",1)):
            self.cv.bind("<"+key+">",lambda e,d=direction:self.choose(values[(values.index(self.value)+d)%len(values)]))
        self.trace=variable.trace_add("write",lambda *_:self.set(variable.get())) if variable else None

    def hit(self,event):
        if super().hit(event) is None:return None
        return event.x*len(self.values)//self._canvas.winfo_width()

    def invoke(self,index=None):
        if index is not None:self.choose(self.values[index])

    def choose(self,value):
        if value==self.value:return
        self.set(value)
        if self.variable:self.variable.set(value)
        self.command(value)

    def set(self,value):
        if value not in self.values or self.value==value:return
        self.value=value
        self.animate("position",self.pos,self.values.index(value),self.slide)

    def slide(self,value):
        self.pos=value
        self.paint()

    def get(self):return self.value

    def render(self,w,h):
        gap=max(2,round(4*self.scale))
        cell=(w-2*gap)/len(self.values)
        layer(self,plate(self,"track",(w,h),focus=self.focused))
        size=(max(4,round(cell)),max(4,h-2*gap))
        cv=self._canvas
        if self.hover is not None and self.values[self.hover]!=self.value:
            layer(self,plate(self,"chip",size,intensity=self.heat,pressed=self.pressed==self.hover),
                  round(gap+self.hover*cell),gap,"hover")
        else:cv.delete("hover")
        layer(self,plate(self,"selector",size,pressed=self.pressed is not None),
              round(gap+self.pos*cell),gap,"selected")
        cv.tag_raise("selected")
        for i,v in enumerate(self.values):
            active=abs(self.pos-i)<.5
            self.caption(gap+(i+.5)*cell,h/2,v,"white" if active else tone(T.ink),bold=active)

    def destroy(self):
        if self.trace:self.variable.trace_remove("write",self.trace)
        super().destroy()


class Combo(Button):
    def __init__(self,parent,values,command):
        self.values=values
        self.callback=command
        self.value=values[0]
        self.popup=None
        width=min(295,max(164,max(len(v) for v in values)*10+53))
        super().__init__(parent,text="",command=self.open,width=width,role="secondary")
        self.tip=Tooltip(self)
        self._canvas.bind("<Down>",lambda _:self.open())

    def render(self,w,h):
        s=self.scale
        layer(self,plate(self,"secondary",(w,h),focus=self.focused,intensity=self.heat,pressed=self.pressed is not None))
        text=self.value if len(self.value)<=23 else self.value[:22]+"…"
        self.caption(T.padding*s,h/2,text,tone(T.ink),"w")
        x,y=w-18*s,h/2
        self._canvas.create_line(x-4*s,y-2*s,x,y+2*s,x+4*s,y-2*s,
                                 fill=tone(T.ink),width=2*s,capstyle="round",joinstyle="round",tags="ink")

    def set(self,value):
        self.value=value
        self.paint()

    def get(self):return self.value
    def open(self):
        if self.popup:return
        def pick(value):
            self.set(value);self.callback(value)
        self.popup=menu=Menu(self,self.values,self.value,pick,self._canvas)
        menu.bind("<Destroy>",lambda e:setattr(self,"popup",None) if e.widget is menu else None,add="+")
        menu.show(self.winfo_rootx(),self.winfo_rooty()+self.winfo_height(),self.winfo_width())


class Menu(tk.Toplevel):
    def __init__(self,parent,values,selected,callback,focus,disabled=()):
        super().__init__(parent,bg=tone(CARD),borderwidth=0,highlightthickness=0)
        self.withdraw();self.overrideredirect(True)
        if parent.winfo_toplevel().winfo_viewable():self.transient(parent.winfo_toplevel())
        self.prior=parent.grab_current();self.return_focus=focus
        self.items=[]
        def pick(value):
            self.close();callback(value)
        for value in values:
            b=Button(self,text=value,role="selected" if value==selected else "menu",
                     command=lambda v=value:pick(v))
            b.pack(fill="x",padx=4,pady=2)
            if value in disabled:b.configure(state="disabled")
            else:self.items.append(b)
        self.selected=values.index(selected) if selected in values else 0
        for i,b in enumerate(self.items):
            for k,d in (("Up",-1),("Down",1),("Tab",1),("Shift-Tab",-1)):
                b._canvas.bind("<"+k+">",lambda e,j=(i+d)%len(self.items):(self.items[j]._canvas.focus_set(),"break")[1])
        self.bind("<Escape>",lambda _:self.close())
        self.bind("<ButtonPress-1>",self.outside,add="+")

    def outside(self,event):
        if not (0<=event.x_root-self.winfo_rootx()<self.winfo_width() and
                0<=event.y_root-self.winfo_rooty()<self.winfo_height()):self.close()

    def close(self):
        self.destroy()
        if self.prior and self.prior.winfo_exists():self.prior.grab_set()
        if self.return_focus.winfo_exists() and self.return_focus.winfo_viewable():self.return_focus.focus_set()

    def show(self,x,y,width):
        self.update_idletasks();height=self.winfo_reqheight()
        import win32api
        monitor=win32api.MonitorFromPoint((x,y),2)
        left,top,right,bottom=win32api.GetMonitorInfo(monitor)["Work"]
        if y+height>bottom:
            y-=height
            if isinstance(self.master,Combo):y-=self.master.winfo_height()
        y=max(top,y)
        x=max(left,min(x,right-width))
        tk.Toplevel.geometry(self,f"{width}x{height}{x:+d}{y:+d}")
        self.attributes("-topmost",True)
        self.deiconify();self.lift();self.update_idletasks()
        # Clip the popup HWND, including its background, to a single rounded outline.
        hwnd=wintypes.HWND(int(self.frame(),0))
        gdi=ctypes.windll.gdi32
        gdi.CreateRoundRectRgn.restype=wintypes.HANDLE
        diameter=round(26*self.master._get_widget_scaling()) if hasattr(self.master,"_get_widget_scaling") else 26
        region=wintypes.HANDLE(gdi.CreateRoundRectRgn(0,0,width+1,height+1,diameter,diameter))
        if not ctypes.windll.user32.SetWindowRgn(hwnd,region,True):gdi.DeleteObject(region)
        self.grab_set();self.items[self.selected]._canvas.focus_force()
        self.bind("<FocusOut>",self.check_focus,add="+")

    def check_focus(self,event):
        def dismiss():
            if self.winfo_exists() and self.focus_displayof() is None:self.close()
        self.after_idle(dismiss)


class TrayIcon(pystray.Icon):
    def __init__(self,*args,ui,**kw):
        self.ui=ui
        super().__init__(*args,**kw)

    def _on_notify(self,wparam,lparam):
        if lparam==0x0205 and self.ui.glass:  # WM_RBUTTONUP on the shell notification thread
            self.ui.h.loop.call_soon_threadsafe(self.ui.tray_menu)
            return
        return super()._on_notify(wparam,lparam)


class Tooltip:
    def __init__(self,owner):
        self.owner=owner;self.job=None;self.window=None
        owner.bind("<Enter>",self.enter);owner.bind("<Leave>",self.leave)
        owner.bind("<ButtonPress-1>",self.leave)
        tk.Misc.bind(owner,"<Destroy>",self.leave,add="+")
    def enter(self,event):
        self.leave()
        if len(self.owner.value)>23:self.job=self.owner.after(550,self.show)
    def leave(self,event=None):
        if self.job:self.owner.after_cancel(self.job);self.job=None
        if self.window:self.window.destroy();self.window=None
    def show(self):
        self.job=None
        w=self.window=c.CTkToplevel(self.owner,fg_color=CARD)
        w.withdraw();w.overrideredirect(True);w.transient(self.owner.winfo_toplevel())
        c.CTkLabel(w,text=self.owner.value,fg_color=FIELD,text_color=INK,corner_radius=8).pack(ipadx=6)
        tk.Toplevel.geometry(w,f"{self.owner.winfo_rootx():+d}{self.owner.winfo_rooty()+self.owner.winfo_height():+d}")
        w.deiconify()


def edit_menu(widget, editor):
    def show(event):
        actions={"复制":"<<Copy>>"}
        if str(editor.cget("state"))=="normal":
            actions.update({"剪切":"<<Cut>>","粘贴":"<<Paste>>","撤销":"<<Undo>>"})
        menu=Menu(widget,list(actions),None,lambda name:editor.event_generate(actions[name]),editor)
        menu.show(event.x_root,event.y_root,round(widget._apply_widget_scaling(120)))
        return "break"
    editor.bind("<Button-3>",show,add="+")
    editor.bind("<Shift-F10>",show,add="+")


class Entry(c.CTkEntry):
    def _create_grid(self):
        super()._create_grid()
        self._entry.grid_configure(sticky="ew",padx=round(15*self._get_widget_scaling()),pady=0)

    def __init__(self,parent,**kw):
        kw.update(fg_color=FIELD,border_color=EDGE,text_color=INK,corner_radius=T.radius,border_width=1,height=T.height)
        super().__init__(parent,**kw)
        self._entry.configure(selectbackground=tone(ACCENT),selectforeground="white")
        self.bind("<FocusIn>",lambda _:self.configure(border_color=FOCUS))
        self.bind("<FocusOut>",lambda _:self.configure(border_color=EDGE))
        self._canvas.bind("<Configure>",lambda e:draw_field(self))
        edit_menu(self,self._entry)
        self._entry.bind("<<Undo>>",self.undo,add="+")
        self.history=[]
        self.buffer=tk.StringVar(self,value=self.get())
        self._entry.configure(textvariable=self.buffer)
        self.previous=self.buffer.get()
        self.trace=self.buffer.trace_add("write",self.record)
        self.bind("<Control-z>",self.undo)
        if self.cget("show"):self.bind("<FocusOut>",lambda _:self.history.clear())

    def record(self,*_):
        value=self.buffer.get()
        if value!=self.previous:
            self.history.append(self.previous);del self.history[:-50]
            self.previous=value

    def undo(self,_):
        if self.history:
            self.previous=self.history.pop();self.buffer.set(self.previous)
            self._entry.icursor("end")
        return "break"

    def destroy(self):
        self.buffer.trace_remove("write",self.trace)
        super().destroy()

    def mark_invalid(self):
        self.configure(border_color=("#AD354D","#FF98A7"))

    def _draw(self,*args,**kw):
        super()._draw(*args,**kw)
        draw_field(self)


class Textbox(c.CTkTextbox):
    def __init__(self,parent,**kw):
        kw.update(fg_color=FIELD,text_color=INK,border_color=EDGE,border_width=1,corner_radius=T.radius,
                  scrollbar_button_color=EDGE,scrollbar_button_hover_color=FOCUS,undo=True)
        super().__init__(parent,**kw)
        self._canvas.bind("<Configure>",lambda e:draw_field(self))
        edit_menu(self,self._textbox)
        self.bind("<FocusIn>",lambda _:self.configure(border_color=FOCUS))
        self.bind("<FocusOut>",lambda _:self.configure(border_color=EDGE))


    def _draw(self,*args,**kw):
        super()._draw(*args,**kw)
        draw_field(self)


class Dialog(c.CTkToplevel):
    def __init__(self,parent,**kw):
        super().__init__(parent,**kw)
        from glass_dashboard import title_bar
        self.after_idle(lambda:title_bar(self,True,c.get_appearance_mode()=="Dark") if self.winfo_exists() else None)


class ClassicScrollPage(c.CTkScrollableFrame):
    """Keep CTk's Classic visuals and release the bindings it installs in its constructor."""
    def __init__(self,parent,**kw):
        self.listeners=[]
        super().__init__(parent,**kw)

    def bind_all(self,sequence=None,func=None,add=None):
        handle=super().bind_all(sequence,func,add)
        if func and handle:self.listeners.append((sequence,handle))
        return handle

    def destroy(self):
        root=self._root()
        while self.listeners:
            sequence,handle=self.listeners.pop()
            root._unbind(("bind","all",sequence),handle)
        super().destroy()


class ScrollPage(c.CTkFrame):
    """Move one opaque content window inside a fixed, clipped parent. No Canvas yview bitmap copies."""
    def __init__(self,parent):
        self.shell=c.CTkFrame(parent,fg_color=BG,corner_radius=0)
        self.viewport=tk.Frame(self.shell,bg=tone(BG),bd=0,highlightthickness=0)
        self.bar=Scrollbar(self.shell,width=13,corner_radius=6,fg_color=BG,
                                button_color=EDGE,button_hover_color=FOCUS,command=self.yview)
        self.bar.pack(side="right",fill="y")
        self.viewport.pack(fill="both",expand=True)
        # Keep child HWNDs outside the viewport's own background erase region.
        hwnd=wintypes.HWND(self.viewport.winfo_id())
        api=ctypes.windll.user32
        api.SetWindowLongW(hwnd,-16,api.GetWindowLongW(hwnd,-16) | 0x02000000)  # WS_CLIPCHILDREN
        super().__init__(self.viewport,fg_color=BG,corner_radius=0)
        self.offset=0;self.pending=None;self.remainder=0.
        tk.Place.place(self,x=0,y=0,relwidth=1)
        self.viewport.bind("<Configure>",self.schedule)
        tk.Misc.bind(self,"<Configure>",self.schedule,add="+")
        self.top=self.winfo_toplevel()
        self.bindings=[]
        for seq in ("<MouseWheel>","<Prior>","<Next>","<Home>","<End>","<FocusIn>"):
            fn=lambda e,s=seq:self.input(e,s)
            self.bindings.append((seq,self.top.bind(seq,fn,add="+")))

    def input(self,event,seq):
        w=event.widget
        while w and w is not self.viewport:
            if isinstance(w,(tk.Entry,tk.Text)) and seq not in ("<FocusIn>","<MouseWheel>"):return
            if isinstance(w,tk.Text) and seq=="<MouseWheel>":return
            w=getattr(w,"master",None)
        if not w or not self.viewport.winfo_ismapped():return
        if seq=="<FocusIn>":
            if event.widget is not self.focus_get():return
            y=event.widget.winfo_rooty()-w.winfo_rooty()
            low=y+event.widget.winfo_height()-w.winfo_height()
            self.offset+=min(0,y)+max(0,low)
        elif seq=="<MouseWheel>":
            self.remainder-=event.delta*self._get_widget_scaling()/3
            step=int(self.remainder);self.remainder-=step;self.offset+=step
        elif seq=="<Home>":self.offset=0
        elif seq=="<End>":self.offset=self.winfo_reqheight()
        else:self.offset+=w.winfo_height()*(1 if seq=="<Next>" else -1)
        self.schedule()
        if seq!="<FocusIn>":return "break"

    def yview(self,action,value,unit=None):
        if action=="moveto":self.offset=round(float(value)*self.winfo_reqheight())
        else:self.offset+=int(value)*(self.viewport.winfo_height() if unit=="pages" else 18)
        self.schedule()

    def schedule(self,event=None):
        if self.pending is None:self.pending=self.after_idle(self.layout)

    def layout(self):
        self.pending=None
        height=max(1,self.winfo_reqheight());visible=self.viewport.winfo_height()
        self.offset=max(0,min(self.offset,height-visible))
        if int(self.place_info().get("y",0))!=-self.offset:
            tk.Place.place_configure(self,y=-self.offset)
        self.bar.set(self.offset/height,min(1,(self.offset+visible)/height))

    def _set_appearance_mode(self,mode):
        super()._set_appearance_mode(mode)
        self.viewport.configure(bg=tone(BG))

    def pack(self,**kw):self.shell.pack(**kw)
    def pack_forget(self):self.shell.pack_forget()

    def destroy(self):
        if self.pending:self.after_cancel(self.pending)
        for seq,handler in self.bindings:self.top.unbind(seq,handler)
        super().destroy()


def refresh_materials(parent):
    for widget in parent.winfo_children():
        if isinstance(widget,(Card,Control,Entry,Textbox)):
            widget._draw()
        else:
            refresh_materials(widget)
        if isinstance(widget,Card):refresh_materials(widget)
