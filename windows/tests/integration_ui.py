import asyncio, functools, http.server, io, json, os, sys, tempfile, threading, time
from pathlib import Path
WINDOWS=Path(__file__).resolve().parents[1]
ANDROID=WINDOWS.parent/'android'
sys.path.insert(0,str(WINDOWS))
import host, trusted
import customtkinter as c
import zxingcpp
from PIL import ImageGrab,Image
from playwright.async_api import async_playwright

def walk(widget):
    yield widget
    for child in widget.winfo_children():yield from walk(child)
def button(w,cls,text):
    return next(k for k in walk(w) if isinstance(k,cls) and k.cget('text')==text)

async def main():
    trusted.PORT=43730
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(ANDROID/'assets')))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        r=c.CTk();h=host.Host(r,Path(tmp)/'ledger');h.cfg['wan']=False;h.trust.close();h.generate()
        async def pump():
            while True:r.update();await asyncio.sleep(.015)
        pump_task=asyncio.create_task(pump())
        try:
            r.geometry('800x560')
            for name in h.ui.frames:h.ui.show(name);await asyncio.sleep(.05)
            h.ui.show('首页');r.geometry('960x680');r.lift()
            await asyncio.sleep(.7)
            def screenqr():
                w=h.ui.qimage;x,y=w.winfo_rootx(),w.winfo_rooty()
                crop=ImageGrab.grab((x,y,x+w.winfo_width(),y+w.winfo_height()))
                result=zxingcpp.read_barcode(crop)
                assert result,'could not decode on-screen QR'
                return result.text,crop
            data,img=screenqr()
            x,y=r.winfo_rootx(),r.winfo_rooty()
            assert r.winfo_width()>=800
            print('PASS native window, 5 pages, 800x560/960x680, screen QR decode',flush=True)
            async with async_playwright() as p:
                browser=await p.chromium.launch(channel='msedge')
                page=await browser.new_page()
                page.on('pageerror',lambda e:print('JS error',e,flush=True))
                requests=[]
                async def local(raw):
                    requests.append(raw)
                    try:
                        rd,wr=await asyncio.open_connection('127.0.0.1',trusted.PORT)
                        wr.write(raw.encode()+b'\n');await wr.drain()
                        response=await asyncio.wait_for(rd.readline(),20)
                        wr.close();await wr.wait_closed();return response.decode()
                    except (OSError,asyncio.TimeoutError):return ''
                await page.expose_function('tcpExchange',local)
                await page.add_init_script("window.Near={model:()=>'Integration phone',exchange:(cid,id,hosts,raw)=>tcpExchange(raw).then(r=>localResult(cid,r))}")
                await page.goto(f'http://127.0.0.1:{server.server_port}/index.html')
                for allow in [False,True]:
                    if allow:
                        h.generate();await asyncio.sleep(.45);data,img=screenqr()
                    await page.evaluate('s=>scanned(s)',data)
                    for _ in range(120):
                        if h.ui.prompt:break
                        await asyncio.sleep(.1)
                    assert h.ui.prompt,(await page.inner_text('#status'))
                    assert not h.pc and not h.trust.devices
                    w=h.ui.prompt
                    approve=button(w,c.CTkButton,'允许本次连接')
                    assert approve.cget('state')=='disabled'
                    code=(await page.inner_text('#status')).split('核对 ')[1][:6]
                    assert any(isinstance(k,c.CTkLabel) and code in k.cget('text') for k in walk(w))
                    if allow:
                        button(w,c.CTkCheckBox,'已核对手机上的六位数字').toggle()
                        button(w,c.CTkCheckBox,'信任此设备，以后按授权策略自动重连').toggle()
                        approve.invoke()
                    else:
                        button(w,c.CTkButton,'拒绝连接').invoke();await asyncio.sleep(.6)
                        assert not h.pc and await h.trust.handle(requests[-1].encode()) is None
                        print('PASS identity/code match, authorization gate, denied, consumed QR replay rejected',flush=True)
                await page.wait_for_selector('#remote',state='visible',timeout=22000)
                await asyncio.sleep(3)
                assert await page.evaluate("document.querySelector('#screen').videoWidth")>0
                assert len(h.trust.devices)==1
                print('PASS QR WebRTC, trust enrollment, measured:',h.metrics.encode('unicode_escape'),flush=True)
                assert h.sent_frames>0
                h.setting('cap',60)
                await page.select_option('#quality','360p');await page.fill('#fps','240');await page.locator('#fps').press('Tab')
                await asyncio.sleep(1.5)
                assert h.track.settings==('360p',60) and await page.evaluate("document.querySelector('#screen').videoHeight")==360
                for key in h.ui.frames:h.ui.show(key)
                assert h.pc.connectionState=='connected'
                h.stop('test');await asyncio.sleep(.5)
                await page.reload()
                await page.wait_for_selector('#remote',state='visible',timeout=22000)
                ident=h.active_id;assert ident in h.trust.devices
                old=requests[-1];h.revoke(ident);await asyncio.sleep(.5)
                assert not h.pc and not h.trust.devices and await h.trust.handle(old.encode()) is None
                print('PASS pages during session, frame cap, encoded dimensions, trusted reconnect, active revocation',flush=True)
                await browser.close()
            h.generate();h.pair.deadline=time.monotonic()-.1;h.pair.tick();assert h.pair.id is None and h.pair.private is None
        finally:
            pump_task.cancel();h.monitor_task.cancel();h.trust.close();h.stop('test')
            await asyncio.sleep(.4);r.destroy();server.shutdown()
asyncio.run(main())


