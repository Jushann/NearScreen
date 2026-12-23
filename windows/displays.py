"""Win32 active desktop inventory. Report physical pixels even on mixed-DPI monitors."""
import ctypes
import hashlib
import win32api as win
import pywintypes
import ifaddr


class _Source(ctypes.Structure):
    _fields_=[("adapter",ctypes.c_byte*8),("id",ctypes.c_uint),("mode",ctypes.c_uint),("flags",ctypes.c_uint)]


class _Path(ctypes.Structure):
    _fields_=[("source",_Source),("adapter",ctypes.c_byte*8),("target",ctypes.c_uint),
              ("mode",ctypes.c_uint),("technology",ctypes.c_uint),("rest",ctypes.c_uint*8)]


class _Name(ctypes.Structure):
    _fields_=[("kind",ctypes.c_uint),("size",ctypes.c_uint),("adapter",ctypes.c_byte*8),
              ("id",ctypes.c_uint),("name",ctypes.c_wchar*32)]


class _Color(ctypes.Structure):
    _fields_=[("kind",ctypes.c_uint),("size",ctypes.c_uint),("adapter",ctypes.c_byte*8),
              ("id",ctypes.c_uint),("flags",ctypes.c_uint),("encoding",ctypes.c_uint),
              ("bits",ctypes.c_uint),("mode",ctypes.c_uint)]


def virtual_sources(colors=None):
    """Query active display paths. Never reconfigure a clone or an indirect wired dock."""
    u=ctypes.windll.user32
    paths,modes=ctypes.c_uint(),ctypes.c_uint()
    if u.GetDisplayConfigBufferSizes(2,ctypes.byref(paths),ctypes.byref(modes)):return set()
    data=(_Path*paths.value)()
    mode_buffer=ctypes.create_string_buffer(64*modes.value)
    if u.QueryDisplayConfig(2,ctypes.byref(paths),data,ctypes.byref(modes),mode_buffer,None):return set()
    result={}
    for path in data[:paths.value]:
        source=path.source
        query=_Name(1,ctypes.sizeof(_Name),source.adapter,source.id)
        if u.DisplayConfigGetDeviceInfo(ctypes.byref(query)):return set()
        result.setdefault(query.name,[]).append(path.technology)
        if colors is not None:
            info=_Color(15,36,path.adapter,path.target)
            white=_Color(11,24,path.adapter,path.target)
            nits=round(80*white.flags/1000) if not u.DisplayConfigGetDeviceInfo(ctypes.byref(white)) else 80
            if not u.DisplayConfigGetDeviceInfo(ctypes.byref(info)):
                color=dict(supported=bool(info.flags&16),active=info.mode==2,bits=info.bits,white=nits)
            else:
                info=_Color(9,32,path.adapter,path.target)
                if u.DisplayConfigGetDeviceInfo(ctypes.byref(info)):continue
                color=dict(supported=bool(info.flags&1),active=bool(info.flags&2 and info.bits>=10),bits=info.bits,white=nits)
            colors[query.name]=color if query.name not in colors else {}
    return {name for name,outputs in result.items() if outputs==[17]}


def inventory(local=False):
    colors={}
    virtuals=virtual_sources(colors)
    adapters = {}
    for i in range(128):
        try:
            adapter = win.EnumDisplayDevices(None, i)
        except pywintypes.error:
            break
        adapters[adapter.DeviceName] = adapter.DeviceString
    displays = []
    for handle, _, _ in win.EnumDisplayMonitors():
        info = win.GetMonitorInfo(handle)
        device = info["Device"]
        mode = win.EnumDisplaySettings(device, -1)
        try:
            monitor = win.EnumDisplayDevices(device, 0)
            name, uid = monitor.DeviceString, monitor.DeviceID
        except pywintypes.error:
            name, uid = device, device
        if any(s["uid"] == uid for s in displays):
            uid += device
        x, y = ctypes.c_uint(), ctypes.c_uint()
        scale = None
        if not ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(int(handle)), 0,
                                                     ctypes.byref(x), ctypes.byref(y)):
            scale = round(100*x.value/96)
        # Classify known adapters only. Do not invent virtual targets.
        virtual = device in virtuals or any(t in (adapters.get(device, "")+" "+name).lower()
                      for t in ("virtual display", "iddsample", "virtual monitor", "idd driver","虚拟显示"))
        displays.append(dict(uid=uid, name=name or device, primary=bool(info["Flags"] & 1),
                             left=mode.Position_x, top=mode.Position_y, width=mode.PelsWidth,
                             height=mode.PelsHeight, hz=mode.DisplayFrequency, scale=scale,
                             virtual=virtual,hdr=colors.get(device,{})))
        if local:displays[-1]["device"]=device
    for d in displays:
        d["id"] = hashlib.sha256(d.pop("uid").encode()).hexdigest()[:24]
    return displays


def virtual_modes(ident):
    screen=next((d for d in inventory(True) if d["id"]==ident),None)
    if not screen or screen["device"] not in virtual_sources():return {}
    device=screen["device"]
    modes={}
    for n in range(2048):
        try:mode=win.EnumDisplaySettings(device,n)
        except pywintypes.error:break
        if mode.BitsPerPel!=32 or mode.DisplayFrequency<2:continue
        label=f"{mode.PelsWidth}×{mode.PelsHeight} · {mode.DisplayFrequency} Hz"
        modes[label]=(device,mode)
    return modes


def apply_virtual_mode(ident,label):
    """Only locally confirmed modes from this driver's current enumeration."""
    import win32con as c
    candidate=virtual_modes(ident).get(label)
    if not candidate:return False
    device,mode=candidate
    mode.Fields=c.DM_PELSWIDTH|c.DM_PELSHEIGHT|c.DM_DISPLAYFREQUENCY
    if win.ChangeDisplaySettingsEx(device,mode,c.CDS_TEST)!=0:return False
    if device not in virtual_sources():return False
    return win.ChangeDisplaySettingsEx(device,mode,0)==0


def snapshot():
    return inventory(), [(ip.ip,ip.network_prefix) for adapter in ifaddr.get_adapters()
                         for ip in adapter.ips if isinstance(ip.ip,str)]
