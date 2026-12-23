package org.nearscreen.controller;

import android.app.Activity;
import android.content.pm.ActivityInfo;
import android.media.*;
import android.os.*;
import android.util.Base64;
import android.view.*;
import android.webkit.*;
import android.widget.FrameLayout;
import org.json.*;
import java.nio.ByteBuffer;
import java.util.HashMap;
import java.util.concurrent.Semaphore;

/** SurfaceView keeps the HDR layer out of the WebView's SDR texture compositor. */
public final class HdrOutput implements SurfaceHolder.Callback {
    private final Activity owner;
    private final WebView page;
    private final FrameLayout root;
    private final SurfaceView view;
    private final HandlerThread thread=new HandlerThread("NearScreen HDR");
    private final Handler worker;
    private final Semaphore credits=new Semaphore(4);
    private final HashMap<Long,Integer> waiting=new HashMap<>();
    private final String[] names=new String[3];
    private final String[] mime={"","video/hevc","video/av01"};
    private volatile int session;
    private volatile boolean ready;
    private MediaCodec codec;
    private int format,width,height,epoch,transfer;
    private byte[] buffer;
    private int offset,frame;
    private long stamp;
    private volatile boolean showing;
    HdrOutput(Activity owner,WebView page,FrameLayout root){
        this.owner=owner;this.page=page;this.root=root;
        view=new SurfaceView(owner);
        view.setVisibility(View.GONE);
        view.getHolder().addCallback(this);
        root.addView(view,0,new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
        root.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{if(showing)fit(width,height);});
        thread.start();worker=new Handler(thread.getLooper());
    }
    boolean visible(){return showing;}
    private void fit(int w,int h){
        if(w<1||h<1||root.getWidth()==0||root.getHeight()==0)return;
        double scale=Math.min((double)root.getWidth()/w,(double)root.getHeight()/h);
        int sw=(int)Math.round(w*scale),sh=(int)Math.round(h*scale);
        if(sw!=view.getLayoutParams().width||sh!=view.getLayoutParams().height)
            view.setLayoutParams(new FrameLayout.LayoutParams(sw,sh,Gravity.CENTER));
    }
    @JavascriptInterface public String capabilities(){
        if(Build.VERSION.SDK_INT<29)return "{}";
        try{
            Display display=owner.getWindowManager().getDefaultDisplay();
            Display.HdrCapabilities hdr=display.getHdrCapabilities();
            boolean pq=false,hlg=false;
            for(int kind:hdr.getSupportedHdrTypes()){
                if(kind==Display.HdrCapabilities.HDR_TYPE_HDR10)pq=true;
                if(kind==Display.HdrCapabilities.HDR_TYPE_HLG)hlg=true;
            }
            JSONObject modes=new JSONObject();
            for(int id=1;id<=2;id++){
                for(MediaCodecInfo info:new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()){
                    if(info.isEncoder()||!info.isHardwareAccelerated()||info.isAlias())continue;
                    try{
                        MediaCodecInfo.CodecCapabilities caps=info.getCapabilitiesForType(mime[id]);
                        boolean ten=false;
                        for(MediaCodecInfo.CodecProfileLevel p:caps.profileLevels){
                            if(id==1 && (p.profile==2||p.profile==4096||p.profile==8192))ten=true;
                            if(id==2 && (p.profile==2||p.profile==4096||p.profile==8192))ten=true;
                        }
                        if(!ten)continue;
                        JSONArray supported=new JSONArray();
                        MediaCodecInfo.VideoCapabilities v=caps.getVideoCapabilities();
                        for(int[] size:CodecSupport.SIZES)for(int dir=0;dir<2;dir++){
                            int w=size[dir],h=size[1-dir];
                            if(!v.isSizeSupported(w,h))continue;
                            int max=Math.min(240,v.getSupportedFrameRatesFor(w,h).getUpper().intValue());
                            if(max>=30&&v.areSizeAndRateSupported(w,h,max))
                                supported.put(new JSONArray().put(w).put(h).put(max));
                        }
                        if(supported.length()>0){
                            names[id]=info.getName();modes.put(id==1?"hevc":"av1",supported);break;
                        }
                    }catch(IllegalArgumentException ignored){}
                }
            }
            return new JSONObject().put("pq",pq).put("hlg",hlg).put("modes",modes).toString();
        }catch(Exception e){return "{}";}
    }
    private void notifyPage(int token,String event){
        owner.runOnUiThread(()->{
            if(token!=0&&session==token&&!owner.isDestroyed())page.evaluateJavascript(
                "window.hdrEvent?.("+token+","+event+")",null);
        });
    }
    @JavascriptInterface public void start(int token){
        owner.runOnUiThread(()->{
            if(owner.isDestroyed()||token<=0)return;
            session=token;
            view.setVisibility(View.VISIBLE);
            if(ready)notifyPage(token,"'ready'");
        });
    }
    @Override public void surfaceCreated(SurfaceHolder holder){ready=true;notifyPage(session,"'ready'");}
    @Override public void surfaceChanged(SurfaceHolder holder,int fmt,int w,int h){}
    @Override public void surfaceDestroyed(SurfaceHolder holder){
        ready=false;
        if(session!=0)notifyPage(session,"'failed'");
        worker.post(this::release);
    }
    private void release(){
        MediaCodec c=codec;codec=null;waiting.clear();
        if(c!=null){try{c.release();}catch(RuntimeException ignored){}}
    }
    private void configure(int token,int kind,int w,int h,int e,int tr) throws Exception {
        release();
        format=kind;width=w;height=h;epoch=e;transfer=tr;
        MediaFormat mf=MediaFormat.createVideoFormat(mime[kind],w,h);
        mf.setInteger(MediaFormat.KEY_COLOR_STANDARD,MediaFormat.COLOR_STANDARD_BT2020);
        mf.setInteger(MediaFormat.KEY_COLOR_TRANSFER,tr);
        mf.setInteger(MediaFormat.KEY_COLOR_RANGE,MediaFormat.COLOR_RANGE_LIMITED);
        mf.setInteger(MediaFormat.KEY_PROFILE,2);
        mf.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,4194304);
        codec=MediaCodec.createByCodecName(names[kind]);
        if(Build.VERSION.SDK_INT>=30&&codec.getCodecInfo().getCapabilitiesForType(mime[kind])
            .isFeatureSupported(MediaCodecInfo.CodecCapabilities.FEATURE_LowLatency))mf.setInteger(MediaFormat.KEY_LOW_LATENCY,1);
        codec.configure(mf,view.getHolder().getSurface(),null,0);
        codec.setOnFrameRenderedListener((source,pts,clock)->{
            if(source!=codec||token!=session)return;
            Integer n=waiting.remove(pts);
            if(n==null)return;
            owner.runOnUiThread(()->{
                if(token!=session||owner.isDestroyed())return;
                if(!showing){
                    showing=true;
                    page.setBackgroundColor(0);
                    owner.getWindow().setColorMode(ActivityInfo.COLOR_MODE_HDR);
                }
                fit(w,h);
                notifyPage(token,"'frame',"+e+","+n+","+w+","+h+","+JSONObject.quote(names[kind]));
            });
        },worker);
        codec.start();
    }
    private final Runnable pump=new Runnable(){
        @Override public void run(){
            if(codec==null||session==0)return;
            try{
                MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
                for(int i=0;i<12;i++){
                    int index=codec.dequeueOutputBuffer(info,0);
                    if(index==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED){
                        MediaFormat mf=codec.getOutputFormat();
                        if(mf.getInteger(MediaFormat.KEY_COLOR_STANDARD,-1)!=MediaFormat.COLOR_STANDARD_BT2020 ||
                           mf.getInteger(MediaFormat.KEY_COLOR_TRANSFER,-1)!=transfer)throw new IllegalStateException();
                    }else if(index>=0)codec.releaseOutputBuffer(index,true);
                    else break;
                }
                if(!waiting.isEmpty())worker.postDelayed(this,4);
            }catch(RuntimeException ex){fail();}
        }
    };
    private void fail(){release();notifyPage(session,"'failed'");}
    void cable(byte[] data){
        int token=session;
        if(token!=0&&!accept(token,data))notifyPage(token,"'failed'");
    }
    @JavascriptInterface public synchronized boolean block(int token,String encoded){
        if(session!=token||!ready||encoded.length()>33000)return false;
        try{
            return accept(token,Base64.decode(encoded,Base64.NO_WRAP));
        }catch(RuntimeException e){return false;}
    }
    private synchronized boolean accept(int token,byte[] data){
        if(token==0||token!=session||!ready)return false;
        try{
            ByteBuffer b=ByteBuffer.wrap(data);
            if(b.get()!=1)return false;
            int flags=b.get()&255,kind=flags&3,w=b.getShort()&65535,h=b.getShort()&65535;
            int e=b.getInt(),n=b.getInt(),at=b.getInt(),size=b.getInt();
            long pts=b.getLong();
            if(kind<1||kind>2||names[kind]==null||w<2||w>8192||h<2||h>8192||size<1||size>4194304)return false;
            if(at==0){buffer=new byte[size];offset=0;frame=n;stamp=pts;}
            if(buffer==null||buffer.length!=size||at!=offset||frame!=n||stamp!=pts||b.remaining()>size-at)return false;
            int amount=b.remaining();b.get(buffer,at,amount);offset+=amount;
            if(offset==size){
                if(!credits.tryAcquire())return false;
                byte[] unit=buffer;buffer=null;
                worker.post(()->{
                    try{
                        if(session!=token||!ready)return;
                        int tr=(flags&8)==0?MediaFormat.COLOR_TRANSFER_ST2084:MediaFormat.COLOR_TRANSFER_HLG;
                        if(codec==null||kind!=format||w!=width||h!=height||epoch!=e||transfer!=tr){
                            if((flags&4)==0)throw new IllegalArgumentException();
                            configure(token,kind,w,h,e,tr);
                        }
                        int index=codec.dequeueInputBuffer(25000);
                        if(index<0||waiting.size()>=8)throw new IllegalStateException();
                        codec.getInputBuffer(index).put(unit);
                        waiting.put(pts,n);
                        codec.queueInputBuffer(index,0,size,pts,(flags&4)!=0?MediaCodec.BUFFER_FLAG_KEY_FRAME:0);
                        worker.removeCallbacks(pump);pump.run();
                    }catch(Exception ex){fail();}
                    finally{credits.release();}
                });
            }
            return true;
        }catch(RuntimeException ex){return false;}
    }
    @JavascriptInterface public void stop(){
        session=0;
        worker.removeCallbacks(pump);
        worker.post(this::release);
        owner.runOnUiThread(()->{
            if(session!=0)return;
            if(showing)owner.getWindow().setColorMode(ActivityInfo.COLOR_MODE_DEFAULT);
            showing=false;
            view.setVisibility(View.GONE);
            page.setBackgroundColor(0xff000000);
        });
    }
    void destroy(){stop();thread.quitSafely();}
}
