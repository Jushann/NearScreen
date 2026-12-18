"""Run on an interactive Windows desktop: python integration_scroll.py [screenshot-directory]."""
import asyncio
import ctypes
from ctypes import wintypes
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

import customtkinter as c
from PIL import ImageGrab, ImageChops

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import glass_controls as glass
import host
import trusted


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


async def main():
    trusted.PORT=43839
    root=c.CTk()
    errors=[]
    root.report_callback_exception=lambda cls,exc,tb:errors.append(exc)

    async def pump(seconds=.12):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            root.update()
            await asyncio.sleep(.008)

    def capture(widget):
        x,y=widget.winfo_rootx(),widget.winfo_rooty()
        return ImageGrab.grab((x,y,x+widget.winfo_width(),y+widget.winfo_height())).convert("RGB")

    def save(widget,name):
        if len(sys.argv)>1:
            directory=Path(sys.argv[1]);directory.mkdir(parents=True,exist_ok=True)
            capture(widget).save(directory/(name+".png"))

    with tempfile.TemporaryDirectory() as tmp:
        h=host.Host(root,Path(tmp)/"trusted.bin")
        ui=h.ui
        try:
            root.geometry("960x680+20+20");root.attributes("-topmost",True)
            for scale,theme in [(1,"夜间（深色）"),(1.25,"白天（浅色）"),(1.5,"夜间（深色）")]:
                c.set_widget_scaling(scale);c.set_window_scaling(scale);ui.select_theme(theme)
                for name in ui.frames:ui.show(name);await pump(.06)
                page=ui.frames["设置"];view=page.viewport
                page.yview("moveto",0);await pump()
                for _ in range(12):view.event_generate("<MouseWheel>",delta=-30);await pump(.055)
                assert page.offset>0
                for delta in [120,-120]*5:view.event_generate("<MouseWheel>",delta=delta);await pump(.01)
                cv=page.bar._canvas
                page.yview("moveto",0);await pump()
                x=cv.winfo_width()//2;cv.event_generate("<Motion>",x=x,y=13)
                cv.event_generate("<ButtonPress-1>",x=x,y=13)
                for index in range(24):
                    y=int(cv.winfo_height()*(index+1)/30)
                    cv.event_generate("<B1-Motion>",x=x,y=y)
                    if index==8:root.geometry("840x595")
                    await pump(.012)
                cv.event_generate("<ButtonRelease-1>",x=x,y=y)
                assert page.offset>page.viewport.winfo_height()//3
                root.state("zoomed");await pump();root.state("normal");root.geometry("960x680");await pump()
                page.yview("moveto",.32);await pump(.35)
                actual=capture(view)
                ctypes.windll.user32.RedrawWindow(wintypes.HWND(view.winfo_id()),None,None,0x185)
                root.update_idletasks()
                assert ImageChops.difference(actual,capture(view)).getbbox() is None,scale
                save(root,"settings-"+str(scale))
                print("PASS wheel, scrollbar drag, resize, clean paint",scale,flush=True)
            c.set_widget_scaling(1);c.set_window_scaling(1)
            ui.select_theme("夜间（深色）")
            for name in ("安全","设置"):
                ui.show(name);await pump()
                for control in descendants(ui.frames[name]):
                    if isinstance(control,glass.Switch):
                        old=control.get()
                        # Avoid registering a temporary test process as a real Windows startup app.
                        if control.cget("text")=="登录 Windows 时启动":
                            with patch.object(h,"setting") as setting:
                                control.toggle();setting.assert_called_with("startup",not old);control.toggle()
                        else:
                            control.toggle();assert control.get()!=old;control.toggle()
            ui.show("设置");page.yview("moveto",0);await pump()
            for choice in ("最小化到托盘","直接退出","每次询问"):
                ui.close_picker.choose(choice);assert choice==ui.close_choice()
            ui.close_window();assert ui.close_prompt.winfo_exists()
            ui.close_prompt.event_generate("<Escape>");await pump()
            if ui.close_prompt:ui.close_prompt.destroy();ui.close_prompt=None
            for name in ("设置","画质"):
                ui.show(name);await pump()
                for combo in [w for w in descendants(ui.frames[name]) if isinstance(w,glass.Combo)]:
                    initial=combo.get()
                    for value in combo.values:
                        combo.open();await pump(.035)
                        menu=combo.popup
                        next(b for b in menu.items if b.cget("text")==value).invoke()
                        assert combo.get()==value and combo.popup is None
                    combo.open();next(b for b in combo.popup.items if b.cget("text")==initial).invoke()
            ui.show("设置")
            for entry in ui.entries.values():
                old=entry.get();entry.insert("end","x");entry._entry.event_generate("<<Undo>>")
                assert entry.get()==old
            entry=ui.entries["mqtt"];entry.delete(0,"end");entry.insert(0,"invalid")
            ui.save_network();assert entry.cget("border_color")==("#AD354D","#FF98A7")
            dialogs=[w for w in root.winfo_children() if isinstance(w,glass.Dialog)]
            assert dialogs;dialogs[-1].destroy()
            ui.tray_menu();assert ui.tray_popup.winfo_viewable();ui.tray_popup.close()
            bindings=root.bind_all("<MouseWheel>")
            ui.switch_style("Classic");assert not ui.glass
            ui.switch_style("Liquid Glass");assert ui.entries["mqtt"].get()=="invalid"
            assert bindings==root.bind_all("<MouseWheel>")
            ui.show("设置");await pump(.4);save(root,"settings-top")
            if errors:raise errors[0]
            print("PASS switches, dropdowns, close policies, input undo, validation, tray menu, Classic")
        finally:
            h.trust.close();h.monitor_task.cancel();h.pair.cancel();root.destroy()


if __name__=="__main__":
    asyncio.run(main())
