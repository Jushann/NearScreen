package org.nearscreen.controller;

import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.webkit.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashSet;
import org.json.*;

public final class Controller extends Activity {
    private WebView page;
    private HdrOutput hdrOutput;
    private PermissionRequest pendingAudio;
    private volatile long audioConsent;
    private boolean foreground;
    private TextSync textSync;
    private DocumentStore documents;
    private final CodecSupport codecs=new CodecSupport();
    private volatile boolean usbCable;
    private volatile UsbControl usb;
    private final android.content.BroadcastReceiver cableReceiver=new android.content.BroadcastReceiver(){
        @Override public void onReceive(android.content.Context context,android.content.Intent state){
            usbCable=state.getBooleanExtra("connected",false);
            page.evaluateJavascript("window.usbCableChanged?.("+usbCable+")",null);
        }
    };
    private ValueCallback<android.net.Uri[]> fileChoice;
    private String pendingDownload;
    private android.widget.FrameLayout frame;
    private boolean immersive, darkSurface;
    private boolean toolsPageOpen, deviceDetailOpen;
    private final java.util.concurrent.atomic.AtomicBoolean probing=new java.util.concurrent.atomic.AtomicBoolean();
    private static final String HOME = "https://appassets.androidplatform.net/index.html";
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        page = new WebView(this);
        frame = new android.widget.FrameLayout(this);
        darkSurface=systemNight();
        frame.addView(page);
        hdrOutput=new HdrOutput(this,page,frame);
        page.addJavascriptInterface(hdrOutput,"HdrOutput");
        updateSurface();
        frame.setOnApplyWindowInsetsListener((v, insets) -> {
            if (immersive || glassStyle()) v.setPadding(0,0,0,0);
            else v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                         insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            float density=getResources().getDisplayMetrics().density;
            if(glassStyle() && !immersive){
                safeArea=new int[]{Math.round(insets.getSystemWindowInsetTop()/density),Math.round(insets.getSystemWindowInsetRight()/density),
                    Math.round(insets.getSystemWindowInsetBottom()/density),Math.round(insets.getSystemWindowInsetLeft()/density)};
            }else safeArea=new int[4];
            publishInsets();
            return insets.consumeSystemWindowInsets();
        });
        page.getSettings().setJavaScriptEnabled(true);
        page.getSettings().setDomStorageEnabled(true);
        documents=new DocumentStore(this,page);
        page.addJavascriptInterface(documents,"Documents");
        textSync=new TextSync(this,page);
        page.addJavascriptInterface(textSync,"TextSync");
        page.addJavascriptInterface(new LocalLink(), "Near");
        page.getSettings().setAllowFileAccess(false);
        page.getSettings().setAllowContentAccess(false);
        page.getSettings().setMediaPlaybackRequiresUserGesture(false);
        page.setKeepScreenOn(true);
        page.setWebChromeClient(new WebChromeClient(){
            private boolean glassDialog(String message, JsResult result, boolean confirm){
                if("classic".equals(getSharedPreferences("appearance", MODE_PRIVATE).getString("uiStyle","glass")))return false;
                android.app.AlertDialog.Builder builder=new android.app.AlertDialog.Builder(Controller.this,
                        darkSurface?android.R.style.Theme_Material_Dialog_Alert:android.R.style.Theme_Material_Light_Dialog_Alert).setMessage(message)
                        .setPositiveButton(android.R.string.ok,(dialog,which)->result.confirm())
                        .setOnCancelListener(dialog->result.cancel());
                if(confirm)builder.setNegativeButton(android.R.string.cancel,(dialog,which)->result.cancel());
                android.app.AlertDialog dialog=builder.show();
                float density=getResources().getDisplayMetrics().density;
                android.graphics.drawable.GradientDrawable surface=new android.graphics.drawable.GradientDrawable(
                        android.graphics.drawable.GradientDrawable.Orientation.TL_BR,darkSurface?new int[]{0xff293b58,0xff1c213a}:new int[]{0xfff7faff,0xffe4effc});
                surface.setCornerRadius(24*density);surface.setStroke(Math.max(1,Math.round(density)),0xff536786);
                dialog.getWindow().setBackgroundDrawable(surface);
                int accent=darkSurface?0xffaadaff:0xff235a8a;
                dialog.getButton(-1).setTextColor(accent);
                if(confirm)dialog.getButton(-2).setTextColor(accent);
                return true;
            }
            @Override public boolean onJsConfirm(WebView view,String url,String message,JsResult result){
                return glassDialog(message,result,true);
            }
            @Override public boolean onJsAlert(WebView view,String url,String message,JsResult result){
                return glassDialog(message,result,false);
            }
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<android.net.Uri[]> cb, FileChooserParams params){
                if(fileChoice!=null)fileChoice.onReceiveValue(null);
                fileChoice=cb;
                android.content.Intent pick=new android.content.Intent(android.content.Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(android.content.Intent.CATEGORY_OPENABLE).setType("*/*");
                pick.putExtra(android.content.Intent.EXTRA_ALLOW_MULTIPLE,params.getMode()==FileChooserParams.MODE_OPEN_MULTIPLE);
                try{startActivityForResult(pick,21);}catch(android.content.ActivityNotFoundException ex){
                    fileChoice=null;cb.onReceiveValue(null);
                }
                return true;
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest r){
                if(r==pendingAudio)pendingAudio=null;
            }
            @Override public void onPermissionRequest(PermissionRequest r){
                if(r.getResources().length==1 && PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r.getResources()[0])){
                    if(!foreground || pendingAudio!=null || !HOME.equals(page.getUrl()) ||
                       !"https://appassets.androidplatform.net".equals(r.getOrigin().toString().replaceAll("/$","")) ||
                       android.os.SystemClock.elapsedRealtime()>audioConsent){r.deny();return;}
                    audioConsent=0;
                    if(checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)==android.content.pm.PackageManager.PERMISSION_GRANTED)
                        r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                    else{
                        pendingAudio=r;
                        requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO},18);
                    }
                    return;
                }
                if("https://appassets.androidplatform.net".equals(r.getOrigin().toString().replaceAll("/$","")) &&
                    checkSelfPermission(android.Manifest.permission.CAMERA)==android.content.pm.PackageManager.PERMISSION_GRANTED &&
                    java.util.Arrays.asList(r.getResources()).contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE)){
                    r.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
                } else r.deny();
            }
        });
        page.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v,String url){publishInsets();}
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                String url = r.getUrl().toString();
                String name = r.getUrl().getLastPathSegment();
                UsbControl link=usb;
                if(link!=null && url.startsWith("https://appassets.androidplatform.net/usb/"+link.code+"/")){
                    try{
                        WebResourceResponse image="stream".equals(name)?link.stream():link.image(Integer.parseInt(name));
                        if(image!=null)return image;
                    }catch(NumberFormatException ignored){}
                }
                if (HOME.equals(url) || (("paho.js".equals(name) || "trust.js".equals(name) || "qr.js".equals(name) || "jsQR.js".equals(name) || "operations.js".equals(name) || "preview.js".equals(name) || java.util.Arrays.asList("features.js","advanced.js","sharing.js","recovery.js","transfers.js","keyboard.js","glass.js","glass.css","brand.webp","mascot.webp","preview-glass.webp","preview-classic.webp").contains(name))
                    && url.equals("https://appassets.androidplatform.net/" + name))) {
                    try { return new WebResourceResponse(name.endsWith(".js") ? "application/javascript" : name.endsWith(".css") ? "text/css" : name.endsWith(".webp") ? "image/webp" : "text/html", "utf-8", getAssets().open(name)); }
                    catch (IOException e) { return new WebResourceResponse("text/plain","utf-8",404,"Not Found",java.util.Collections.emptyMap(),new ByteArrayInputStream(new byte[0])); }
                }
                return new WebResourceResponse("text/plain", "utf-8", new ByteArrayInputStream(new byte[0]));
            }
        });
        setContentView(frame);
        android.content.IntentFilter cableFilter=new android.content.IntentFilter("android.hardware.usb.action.USB_STATE");
        android.content.Intent stateNow=registerReceiver(cableReceiver,cableFilter);
        usbCable=stateNow!=null && stateNow.getBooleanExtra("connected",false);
        page.loadUrl(HOME);
    }
    private boolean systemNight(){
        return (getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK)
            == android.content.res.Configuration.UI_MODE_NIGHT_YES;
    }
    @Override public void onConfigurationChanged(android.content.res.Configuration config){
        super.onConfigurationChanged(config);
        page.evaluateJavascript("window.applyAppearance?.()",null);
    }
    private int[] safeArea=new int[4];
    private void publishInsets(){
        String[] sides={"top","right","bottom","left"};
        StringBuilder script=new StringBuilder();
        for(int i=0;i<4;i++)script.append("document.documentElement.style.setProperty('--safe-").append(sides[i]).append("','").append(safeArea[i]).append("px');");
        page.evaluateJavascript(script.toString(),null);
    }
    private boolean glassStyle(){return !"classic".equals(getSharedPreferences("appearance",MODE_PRIVATE).getString("uiStyle","glass"));}
    private void updateSurface(){
        int surfaceColor = immersive ? 0xff000000 : darkSurface ? 0xff12181e : 0xfff5f8fa;
        frame.setBackgroundColor(surfaceColor);
        page.setBackgroundColor(hdrOutput!=null&&hdrOutput.visible()?0:surfaceColor);
        getWindow().setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(surfaceColor));
        int flags = immersive ? View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                : darkSurface ? 0 : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        boolean glass=glassStyle();
        if(glass && !immersive)flags|=View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION;
        getWindow().setStatusBarColor(glass?0:surfaceColor);
        getWindow().setNavigationBarColor(glass?0:surfaceColor);
        if(android.os.Build.VERSION.SDK_INT>=29){
            getWindow().setNavigationBarContrastEnforced(false);
            getWindow().setStatusBarContrastEnforced(false);
        }
        getWindow().getDecorView().setSystemUiVisibility(flags);
        frame.requestApplyInsets();
    }
    public final class LocalLink {
        @JavascriptInterface public void expectMic(){
            audioConsent=android.os.SystemClock.elapsedRealtime()+8000;
        }
        @JavascriptInterface public String videoDecoders(){return codecs.inventory();}
        @JavascriptInterface public boolean prefersUsb(){
            return getSharedPreferences("connections",MODE_PRIVATE).getBoolean("preferUsb",true);
        }
        @JavascriptInterface public boolean saveUsbPreference(boolean enabled){
            return getSharedPreferences("connections",MODE_PRIVATE).edit().putBoolean("preferUsb",enabled).commit();
        }
        @JavascriptInterface public boolean usbCableConnected(){return usbCable;}
        @JavascriptInterface public void usbControl(){runOnUiThread(()->{
            if(usb!=null || !usbCable || isFinishing() || isDestroyed())return;
            usb=new UsbControl((source,kind,sequence)->runOnUiThread(()->{
                if(usb!=source || isDestroyed())return;
                if(kind.equals("end"))usb=null;
                page.evaluateJavascript("window.usbEvent?.("+JSONObject.quote(kind)+","+JSONObject.quote(source.code)+","+sequence+")",null);
            }),(source,payload)->runOnUiThread(()->{
                if(usb==source && !isDestroyed())
                    page.evaluateJavascript("window.usbExtension?.("+JSONObject.quote(source.code)+","+JSONObject.quote(payload)+")",null);
            }),hdrOutput);
            usb.start();
        });}
        @JavascriptInterface public void usbSend(String code,String line){
            UsbControl link=usb;if(link!=null && link.code.equals(code))link.send(line);
        }
        @JavascriptInterface public boolean usbVideoStalled(String code){
            UsbControl link=usb;
            return link==null || !link.code.equals(code) || link.videoStalled();
        }
        @JavascriptInterface public void usbClose(){runOnUiThread(Controller.this::closeUsb);}
        @JavascriptInterface public void streamRefreshRate(int fps) {
            if (fps != 0 && (fps < 30 || fps > 240)) return;
            runOnUiThread(() -> {
                android.view.Display display = getWindowManager().getDefaultDisplay();
                android.view.Display.Mode current = display.getMode();
                float best = 0;
                if (fps > 0) {
                    for (android.view.Display.Mode mode : display.getSupportedModes()) {
                        if (mode.getPhysicalWidth() != current.getPhysicalWidth()
                                || mode.getPhysicalHeight() != current.getPhysicalHeight()) continue;
                        float rate = mode.getRefreshRate();
                        if (best < fps - 0.5f ? rate > best : rate >= fps - 0.5f && rate < best)
                            best = rate;
                    }
                }
                android.view.WindowManager.LayoutParams layout = getWindow().getAttributes();
                if (layout.preferredRefreshRate != best) {
                    layout.preferredRefreshRate = best;
                    getWindow().setAttributes(layout);
                }
            });
        }
        @JavascriptInterface public void deviceDetail(boolean open){runOnUiThread(()->deviceDetailOpen=open);}
        @JavascriptInterface public void probeDevices(String ids){
            if(ids.length()>65536 || !probing.compareAndSet(false,true))return;
            new Thread(()->{
                java.util.HashSet<String> requested=new java.util.HashSet<>(), found=new java.util.HashSet<>();
                try(DatagramSocket sock=new DatagramSocket()){
                    sock.setBroadcast(true);
                    JSONArray list=new JSONArray(ids);
                    for(int i=0;i<list.length();i++){
                        String id=list.optString(i);
                        if(!id.matches("[0-9a-f]{32}"))continue;
                        requested.add(id);
                        byte[] query=("NS1"+id).getBytes(StandardCharsets.US_ASCII);
                        sock.send(new DatagramPacket(query,query.length,InetAddress.getByName("255.255.255.255"),43729));
                    }
                    long end=android.os.SystemClock.elapsedRealtime()+800;
                    while(found.size()<requested.size()){
                        long remaining=end-android.os.SystemClock.elapsedRealtime();
                        if(remaining<=0)break;
                        sock.setSoTimeout((int)remaining);
                        DatagramPacket reply=new DatagramPacket(new byte[64],64);sock.receive(reply);
                        String value=new String(reply.getData(),0,reply.getLength(),StandardCharsets.US_ASCII);
                        if(value.startsWith("NS1") && requested.contains(value.substring(3)))found.add(value.substring(3));
                    }
                }catch(IOException|JSONException ignored){}finally{probing.set(false);}
                String script="devicePresence("+new JSONArray(found)+")";
                runOnUiThread(()->{if(!isDestroyed())page.evaluateJavascript(script,null);});
            },"near-device-list").start();
        }
        @JavascriptInterface public void toolsPage(boolean open){runOnUiThread(()->toolsPageOpen=open);}
        @JavascriptInterface public void showPhoneKeyboard(){
            runOnUiThread(()->{
                if(!immersive||isFinishing()||isDestroyed())return;
                page.requestFocus();
                ((android.view.inputmethod.InputMethodManager)getSystemService(INPUT_METHOD_SERVICE))
                    .showSoftInput(page,android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT);
            });
        }
        @JavascriptInterface public boolean systemDark(){return systemNight();}
        @JavascriptInterface public String uiStyle(){
            return getSharedPreferences("appearance",MODE_PRIVATE).getString("uiStyle","");
        }
        @JavascriptInterface public void saveUiStyle(String style){
            if("classic".equals(style)||"glass".equals(style))
                getSharedPreferences("appearance",MODE_PRIVATE).edit().putString("uiStyle",style).commit();
        }
        @JavascriptInterface public boolean motionAllowed(){
            return android.provider.Settings.Global.getFloat(getContentResolver(),android.provider.Settings.Global.ANIMATOR_DURATION_SCALE,1f)>0;
        }
        @JavascriptInterface public void glassHaptic(){runOnUiThread(()->page.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY));}
        @JavascriptInterface public void themeSurface(boolean dark){runOnUiThread(()->{darkSurface=dark;updateSurface();});}
        @JavascriptInterface public void fullScreen(boolean enable) {
            runOnUiThread(() -> {
                immersive = enable;
                if (android.os.Build.VERSION.SDK_INT >= 28) {
                    android.view.WindowManager.LayoutParams layout=getWindow().getAttributes();
                    layout.layoutInDisplayCutoutMode=enable?android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES:
                        android.view.WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_DEFAULT;
                    getWindow().setAttributes(layout);
                }
                frame.requestApplyInsets();
                updateSurface();
                setRequestedOrientation(enable ? android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                        : android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
            });
        }
        @JavascriptInterface public void smallWindow(){
            runOnUiThread(() -> {
                if(!immersive)return;
                if(getPackageManager().hasSystemFeature("android.software.picture_in_picture")){
                    try{if(enterPictureInPictureMode(new android.app.PictureInPictureParams.Builder()
                        .setAspectRatio(new android.util.Rational(16,9)).build()))return;}catch(RuntimeException ignored){}
                }
                android.widget.Toast.makeText(Controller.this,"设备未允许画中画",android.widget.Toast.LENGTH_SHORT).show();
            });
        }
        @JavascriptInterface public void flipScreen() {
            runOnUiThread(() -> { if(immersive) {
                int rotation=getWindowManager().getDefaultDisplay().getRotation();
                setRequestedOrientation(rotation==android.view.Surface.ROTATION_90 ?
                    android.content.pm.ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE :
                    android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);
            }});
        }
        @JavascriptInterface public String decodeQR(String jpeg){
            if(jpeg.length()>600000)return "";
            try {
                byte[] input=android.util.Base64.decode(jpeg,android.util.Base64.DEFAULT);
                android.graphics.BitmapFactory.Options size=new android.graphics.BitmapFactory.Options();
                size.inJustDecodeBounds=true;
                android.graphics.BitmapFactory.decodeByteArray(input,0,input.length,size);
                if(size.outWidth<1 || size.outHeight<1 || (long)size.outWidth*size.outHeight>2000000)return "";
                android.graphics.Bitmap image=android.graphics.BitmapFactory.decodeByteArray(input,0,input.length);
                if(image==null)return "";
                int width=image.getWidth(),height=image.getHeight();
                int[] pixels=new int[width*height];image.getPixels(pixels,0,width,0,0,width,height);image.recycle();
                com.google.zxing.RGBLuminanceSource src=new com.google.zxing.RGBLuminanceSource(width,height,pixels);
                com.google.zxing.BinaryBitmap bitmap=new com.google.zxing.BinaryBitmap(new com.google.zxing.common.HybridBinarizer(src));
                java.util.EnumMap<com.google.zxing.DecodeHintType,Object> hints=new java.util.EnumMap<>(com.google.zxing.DecodeHintType.class);
                hints.put(com.google.zxing.DecodeHintType.TRY_HARDER,Boolean.TRUE);
                return new com.google.zxing.qrcode.QRCodeReader().decode(bitmap,hints).getText();
            }catch(com.google.zxing.ReaderException | IllegalArgumentException e){return "";}
        }
        @JavascriptInterface public void scanCamera(){
            runOnUiThread(()->{
                if(checkSelfPermission(android.Manifest.permission.CAMERA)==android.content.pm.PackageManager.PERMISSION_GRANTED)
                    page.evaluateJavascript("beginScan()",null);
                else requestPermissions(new String[]{android.Manifest.permission.CAMERA},17);
            });
        }
        @JavascriptInterface public void saveTransfer(String name,String data){
            if(data.length()>11184812)return;
            runOnUiThread(()->{
                if(pendingDownload!=null)return;
                pendingDownload=data;
                android.content.Intent pick=new android.content.Intent(android.content.Intent.ACTION_CREATE_DOCUMENT)
                    .addCategory(android.content.Intent.CATEGORY_OPENABLE).setType("application/octet-stream")
                    .putExtra(android.content.Intent.EXTRA_TITLE,new File(name).getName());
                try{startActivityForResult(pick,22);}catch(android.content.ActivityNotFoundException ex){
                    pendingDownload=null;transferResult("无法打开保存位置");
                }
            });
        }
        @JavascriptInterface public String model() { return android.os.Build.MODEL; }
        @JavascriptInterface public void exchange(String call, String id, String hosts, String request) {
            if (!call.matches("[0-9a-f]{32}") || !id.matches("[0-9a-f]{32}") || request.length() > 65536) return;
            new Thread(() -> {
                String response = "";
                try {
                    LinkedHashSet<String> addresses = new LinkedHashSet<>();
                    byte[] query = ("NS1"+id).getBytes(StandardCharsets.US_ASCII);
                    try (DatagramSocket udp = new DatagramSocket()) {
                        udp.setBroadcast(true);
                        udp.setSoTimeout(450);
                        udp.send(new DatagramPacket(query,query.length,InetAddress.getByName("255.255.255.255"),43729));
                        DatagramPacket reply = new DatagramPacket(new byte[64],64);
                        udp.receive(reply);
                        if (new String(reply.getData(),0,reply.getLength(),StandardCharsets.US_ASCII).equals("NS1"+id))
                            addresses.add(reply.getAddress().getHostAddress());
                    } catch (IOException ignored) {}
                    JSONArray list = new JSONArray(hosts);
                    for (int i=0;i<Math.min(12,list.length());i++) addresses.add(list.getString(i));
                    for (String address : addresses) {
                        if (!address.matches("[0-9.]{7,15}")) continue;
                        try (Socket s = new Socket()) {
                            s.connect(new InetSocketAddress(address,43729),450);
                            s.setSoTimeout(request.contains("\"qr\":1") ? 122000 : 14000);
                            s.getOutputStream().write((request+"\n").getBytes(StandardCharsets.UTF_8));
                            InputStream in = new BufferedInputStream(s.getInputStream());
                            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                            int ch;
                            while (bytes.size()<65536 && (ch=in.read())!=-1 && ch!=10) bytes.write(ch);
                            if (bytes.size()>0 && bytes.size()<65536) {
                                response = bytes.toString("UTF-8");
                                break;
                            }
                        } catch (IOException ignored) {}
                    }
                } catch (Exception ignored) {}
                final String script="localResult("+JSONObject.quote(call)+","+JSONObject.quote(response)+")";
                runOnUiThread(() -> { if (!isDestroyed()) page.evaluateJavascript(script,null); });
            }, "near-local-link").start();
        }
    }
    private void transferResult(String msg){
        runOnUiThread(()->{if(!isDestroyed())android.widget.Toast.makeText(this,msg,android.widget.Toast.LENGTH_SHORT).show();});
    }
    @Override protected void onActivityResult(int request,int result,android.content.Intent data){
        super.onActivityResult(request,result,data);
        android.net.Uri uri=result==RESULT_OK && data!=null?data.getData():null;
        if(request==21 && fileChoice!=null){
            android.content.ClipData items=result==RESULT_OK&&data!=null?data.getClipData():null;
            if(items!=null){
                android.net.Uri[] batch=new android.net.Uri[Math.min(17,items.getItemCount())];
                for(int i=0;i<batch.length;i++)batch[i]=items.getItemAt(i).getUri();
                fileChoice.onReceiveValue(batch);
            }else fileChoice.onReceiveValue(uri==null?null:new android.net.Uri[]{uri});
            fileChoice=null;
        }
        if(request==23)documents.target(uri);
        if(request==22){
            String content=pendingDownload;pendingDownload=null;
            if(uri!=null && content!=null)new Thread(()->{
                try(OutputStream out=getContentResolver().openOutputStream(uri,"wt")){
                    out.write(android.util.Base64.decode(content,android.util.Base64.DEFAULT));
                    transferResult("文件已保存");
                }catch(Exception ex){transferResult("文件保存失败");}
            },"near-save").start();
        }
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){
        super.onRequestPermissionsResult(code,permissions,results);
        if(code==18 && pendingAudio!=null){
            PermissionRequest r=pendingAudio;
            pendingAudio=null;
            if(results.length>0 && results[0]==android.content.pm.PackageManager.PERMISSION_GRANTED && HOME.equals(page.getUrl()))
                r.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
            else r.deny();
        }
        if(code==17)page.evaluateJavascript(results.length>0 && results[0]==android.content.pm.PackageManager.PERMISSION_GRANTED?"beginScan()":"cameraDenied()",null);
    }
    @Override public void onBackPressed() {
        page.evaluateJavascript("window.closeGlassOverlay?.() || false", result->{
            if(!"true".equals(result))normalBack();
        });
    }
    private void normalBack(){
        if (toolsPageOpen) page.evaluateJavascript("closeMoreTools()", null);
        else if (immersive) page.evaluateJavascript("backFromFullscreen()", null);
        else if(deviceDetailOpen)page.evaluateJavascript("closeDeviceDetail()",null);
        else super.onBackPressed();
    }
    private void closeUsb(){
        UsbControl previous=usb;usb=null;
        if(previous!=null)previous.close();
    }
    @Override protected void onResume(){super.onResume();foreground=true;}
    @Override protected void onPause(){
        foreground=false;
        audioConsent=0;
        if(pendingAudio==null)page.evaluateJavascript("window.stopMic?.()",null);
        super.onPause();
    }
    @Override protected void onStop(){
        if(pendingAudio!=null){pendingAudio.deny();pendingAudio=null;}
        page.evaluateJavascript("window.stopMic?.()",null);
        super.onStop();
    }
    @Override public void onDestroy() {
        closeUsb();
        hdrOutput.destroy();
        documents.close();
        textSync.stop();
        unregisterReceiver(cableReceiver);
        page.destroy();
        super.onDestroy();
    }
}
