"""Layered desktop glass. Only the environment and lens masks enter the cache."""
from functools import lru_cache
from dataclasses import dataclass
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageTk
from glass_dashboard import CARD, BG, tone, surface
import customtkinter as c


@dataclass(frozen=True)
class Tokens:
    height: int = 36
    segment: int = 40
    padding: int = 16
    type_size: int = 13
    radius: int = 16
    duration: float = .20
    shadow: tuple = ("#6A90C3","#051129")
    font: str = "Microsoft YaHei UI"
    field: tuple = ("#E8F1FC", "#223653")
    focus: tuple = ("#2673D1", "#71C7FF")
    ink: tuple = ("#173654", "#F1F7FF")
    subtle: tuple = ("#475F7C", "#B9CDE6")
    disabled: tuple = ("#65758B", "#A0B1C7")
    danger: tuple = ("#A52342", "#FFC1CD")


T = Tokens()


@lru_cache(maxsize=8)
def environment(dark, level):
    # Use the same application scene as the navigation, without any content or text.
    return surface("material", (384, 176), dark, level, 1).crop((25, 25, 359, 151))


@lru_cache(maxsize=128)
def rounded(size, radius):
    mask = Image.new("L", (size[0]*3, size[1]*3))
    ImageDraw.Draw(mask).rounded_rectangle((0,0,mask.width-1,mask.height-1), radius*3, fill=255)
    return mask.resize(size, Image.Resampling.LANCZOS)


def fade(height, stops):
    line = Image.new("L", (1,height))
    pen = ImageDraw.Draw(line)
    for (y0,a),(y1,b) in zip(stops,stops[1:]):
        top, bottom = round(y0*(height-1)), round(y1*(height-1))
        for y in range(top,bottom+1):
            pen.point((0,y), round(a+(b-a)*(y-top)/max(1,bottom-top)))
    return line


def overlay(img, color, stops):
    img.paste(color, (0,0,*img.size), fade(img.height,stops).resize(img.size))


def blend(img, color, amount):
    return Image.blend(img, Image.new("RGB",img.size,color),amount)


@lru_cache(maxsize=192)
def lens(size, role, dark, level, scale, intensity=0, pressed=False, focused=False):
    """Sample the blurred scene, refract it near the rim, then add tint and specular layers."""
    w,h=size
    r=min(w//2,h//2,round((18 if role=="card" else T.radius)*scale))
    if role in ("track","thumb","on","off","selector","chip"):r=min(w,h)//2
    ambient=environment(dark,level)
    inset=0 if level in ("fast","off") else (11 if level=="ultra" else 6)
    # A shallow curved lens bends the background toward both edges.
    img=ambient.transform(size,Image.Transform.QUAD,
        (inset,2,0,ambient.height-3,ambient.width,ambient.height,ambient.width-inset,0),
        Image.Resampling.BILINEAR)
    colors={
        "primary":("#1557BD","#175BB7"), "selector":("#3076E4","#2667CE"),
        "on":("#1883ED","#198EF4"), "off":("#A4B6CD","#445777"),
        "danger":("#FFD6DF","#762E48"), "secondary":("#D8EAFE","#354F76"),
        "track":("#C6D9F1","#132540"), "chip":("#BDD8FF","#415F8C"),
        "field":T.field, "card":CARD, "thumb":("#F6FCFF","#EBF8FF"),
        "menu":CARD, "selected":("#C0DFFF","#365F9C")
    }
    pigment=colors[role][dark]
    amount=.72 if role in ("primary","on","selector","danger") else .53
    img=blend(img,pigment,amount if level!="off" else 1)
    if not dark and role in ("primary","selector"):
        img=blend(img,"#0946AC",.49)
    if role in ("card","field"):
        # Tk editors and labels need a quiet center that matches their opaque text plane.
        img=blend(img,pigment,.48)
        edge=min(.44,round(10*scale)/h)
        overlay(img,pigment,[(0,50),(edge,255),(1-edge,255),(1,55)])
    if role in ("selector","thumb","primary","secondary","track","on","off","danger") and level!="off":
        # Internal shadow follows the perimeter, leaving the centre free for the caption.
        shade=rounded(size,r).filter(ImageFilter.GaussianBlur(max(1,scale*2)))
        img=Image.composite(img,blend(img,T.shadow[dark],.32),shade)
    if intensity:img=blend(img,("#79BEFF" if dark else "#68ACFF"),intensity*.032)
    if pressed:img=blend(img,"#0F3472",.16)
    if level!="off":
        shine=36 if dark else 82
        if role in ("primary","selector","on"):shine=44
        if role=="thumb":shine=180
        if role in ("card","field"):shine=17 if dark else 58
        edge=min(.53,9*scale/h)
        overlay(img,"#FFFFFF",[(0,shine),(edge,0),(.76,0),(1,shine//2)])
        if role in ("thumb","selector","on","primary"):
            overlay(img,"#71E4FF",[(0,0),(.60,0),(.94,48),(1,0)])
    rim=Image.new("RGB",size,T.focus[dark] if focused else ("#83A2CB" if dark else "#9DBCE4"))
    if not focused:
        overlay(rim,"#FFFFFF",[(0,177),(.45,15),(.8,0),(1,68)])
        if role in ("primary","on","selector"):rim=blend(rim,"#62BFFF",.48)
    line=max(1,round(scale*(1.65 if focused else .8)))
    if min(size)>line*2:
        inner=(w-2*line,h-2*line)
        rim.paste(img.crop((line,line,w-line,h-line)),(line,line),rounded(inner,max(0,r-line)))
    if role=="card" and dark:rim=Image.blend(rim,Image.new("RGB",size,pigment),.44)
    alpha=rounded(size,r)
    if role in ("chip","selector","thumb"):
        alpha=alpha.point(lambda x:round(x*.91))
    rim.putalpha(alpha)
    return rim


def material(widget):
    return getattr(widget._root(), "glass_level", "balanced")


def plate(widget, role, size, *, focus=False, pressed=False, intensity=0):
    return lens(size,role,c.get_appearance_mode()=="Dark",material(widget),
                round(widget._get_widget_scaling(),3),intensity,pressed,focus)


def layer(widget, image, x=0, y=0, tag="material"):
    canvas=widget._canvas
    if not hasattr(widget,"_layers"):widget._layers={}
    if tag in widget._layers and widget._layers[tag][0] is image and canvas.find_withtag(tag):
        canvas.coords(tag,x,y)
        return
    photo=ImageTk.PhotoImage(image,master=canvas)
    widget._layers[tag]=(image,photo)
    if canvas.find_withtag(tag):
        canvas.coords(tag,x,y)
        canvas.itemconfigure(tag,image=photo)
    else:
        canvas.create_image(x,y,anchor="nw",image=photo,tags=tag,state="disabled")


def draw_field(widget):
    w,h=widget.winfo_width(),widget.winfo_height()
    if min(w,h)<9:return
    editor=getattr(widget,"_entry",None) or widget._textbox
    active=editor.focus_get()==editor
    invalid=widget.cget("border_color")==("#AD354D","#FF98A7")
    base=Image.new("RGB",(w,h),widget._apply_appearance_mode(widget._bg_color))
    pad=max(2,round(2*widget._get_widget_scaling()))
    img=plate(widget,"field",(w-2*pad,h-2*pad),focus=active)
    if active or invalid:
        halo=Image.new("L",(w,h))
        halo.paste(img.getchannel("A"),(pad,pad))
        halo=halo.filter(ImageFilter.GaussianBlur(pad))
        color=tone(("#AD354D","#FF98A7") if invalid else T.focus)
        base.paste(color,(0,0,w,h),halo)
    base.paste(img,(pad,pad),img)
    if invalid:
        ImageDraw.Draw(base).rounded_rectangle((pad,pad,w-pad-1,h-pad-1),radius=h//2,outline=color,width=2)
    layer(widget,base)
    editor.configure(selectbackground=tone(("#2862AC","#3766A9")),selectforeground="white")
