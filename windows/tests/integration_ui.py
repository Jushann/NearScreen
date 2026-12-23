import asyncio, functools, http.server, io, json, os, sys, tempfile, threading, time
from pathlib import Path
WINDOWS=Path(__file__).resolve().parents[1]
ANDROID=WINDOWS.parent/'android'
sys.path.insert(0,str(WINDOWS))
import host, trusted, glass_controls
import customtkinter as c
import zxingcpp
from PIL import ImageGrab,Image
from playwright.async_api import async_playwright

def walk(widget):
    yield widget
    for child in widget.winfo_children():yield from walk(child)
def button(w,cls,text):
    return next(k for k in walk(w) if isinstance(k,cls) and k.cget('text')==text)

async def main(r):
    trusted.PORT=43730
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(ANDROID/'assets')))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with tempfile.TemporaryDirectory() as tmp:
        h=host.Host(r,Path(tmp)/'ledger');h.cfg['wan']=False;h.trust.close();h.generate()
        try:
            r.geometry('800x560')
            for name in h.ui.frames:h.ui.show(name);await asyncio.sleep(.05)
            h.ui.show('首页');r.geometry('960x680');r.lift();r.attributes('-topmost',True)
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
                        h.generate()
                        for _ in range(100):
                            await asyncio.sleep(.05)
                            if h.ui.image is not None:break
                        data,img=screenqr()
                    await page.evaluate('s=>scanned(s)',data)
                    for _ in range(120):
                        if h.ui.prompt:break
                        await asyncio.sleep(.1)
                    assert h.ui.prompt,(await page.inner_text('#status'))
                    assert not h.pc and not h.trust.devices
                    w=h.ui.prompt
                    approve=button(w,glass_controls.Button,'允许本次连接')
                    assert approve.cget('state')=='disabled'
                    code=(await page.inner_text('#status')).split('核对 ')[1][:6]
                    assert any(isinstance(k,c.CTkLabel) and code in k.cget('text') for k in walk(w))
                    if allow:
                        button(w,glass_controls.Checkbox,'已核对手机上的六位数字').toggle()
                        button(w,glass_controls.Checkbox,'信任此设备，以后按授权策略自动重连').toggle()
                        approve.invoke()
                    else:
                        button(w,glass_controls.Button,'拒绝连接').invoke();await asyncio.sleep(.6)
                        assert not h.pc and await h.trust.handle(requests[-1].encode()) is None
                        print('PASS identity/code match, authorization gate, denied, consumed QR replay rejected',flush=True)
                await page.wait_for_selector('#remote',state='visible',timeout=22000)
                for _ in range(100):
                    if await page.evaluate("document.querySelector('#screen').videoWidth") and h.metric_values[0]!='N/A':break
                    await asyncio.sleep(.2)
                assert await page.evaluate("document.querySelector('#screen').videoWidth")>0
                assert len(h.trust.devices)==1
                print('PASS QR WebRTC, trust enrollment, measured:',h.metrics.encode('unicode_escape'),flush=True)
                assert h.sent_frames>0 and h.metric_values[0]!="N/A"
                h.setting('cap',60)
                await page.select_option('#quality','360p');await page.fill('#fps','240');await page.locator('#fps').press('Tab')
                await asyncio.sleep(1.5)
                assert h.track.settings==('360p',60) and await page.evaluate("document.querySelector('#screen').videoHeight")==360
                for key in h.ui.frames:h.ui.show(key)
                assert h.pc.connectionState=='connected'
                ui=h.ui;ui.show("设置");peer=h.pc
                ui.switch_style("Classic");ui.switch_style("Liquid Glass")
                assert h.pc is peer and peer.connectionState=="connected"
                ui.show("首页");await asyncio.sleep(.65)
                ui.stop_btn.invoke();await asyncio.sleep(.5)
                await page.reload()
                assert not await page.evaluate("!!pc"),"explicit stop must suspend automatic reconnect"
                await page.evaluate("async()=>start((await renderDevices())[0])")
                await page.wait_for_selector('#remote',state='visible',timeout=22000)
                ident=h.active_id;assert ident in h.trust.devices
                old=requests[-1];h.revoke(ident);await asyncio.sleep(.5)
                assert not h.pc and not h.trust.devices and await h.trust.handle(old.encode()) is None
                print('PASS pages during session, frame cap, encoded dimensions, trusted reconnect, active revocation',flush=True)
                await browser.close()
            h.generate();h.pair.deadline=time.monotonic()-.1;h.pair.tick();assert h.pair.id is None and h.pair.private is None
        finally:
            h.monitor_task.cancel();h.trust.close();h.stop('test')
            await asyncio.sleep(.4);server.shutdown()
if __name__=="__main__":
    # Run Tk on its owning thread, just like the shipped application.
    loop=asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    root=c.CTk()
    task=loop.create_task(main(root))
    def service():
        loop.call_soon(loop.stop)
        loop.run_forever()
        if task.done():root.quit()
        else:root.after(1,service)
    root.after(0,service);root.mainloop()
    try:task.result()
    finally:
        root.destroy()
        pending=asyncio.all_tasks(loop)
        for future in pending:future.cancel()
        if pending:loop.run_until_complete(asyncio.gather(*pending,return_exceptions=True))
        loop.run_until_complete(loop.shutdown_default_executor())
        loop.close()


