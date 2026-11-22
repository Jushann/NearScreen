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
    private android.widget.FrameLayout frame;
    private boolean immersive, darkSurface;
    private static final String HOME = "https://appassets.androidplatform.net/index.html";
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        page = new WebView(this);
        frame = new android.widget.FrameLayout(this);
        darkSurface=systemNight();
        frame.addView(page);
        updateSurface();
        frame.setOnApplyWindowInsetsListener((v, insets) -> {
            if (immersive) v.setPadding(0,0,0,0);
            else v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                         insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
        page.getSettings().setJavaScriptEnabled(true);
        page.getSettings().setDomStorageEnabled(true);
        page.addJavascriptInterface(new LocalLink(), "Near");
        page.getSettings().setAllowFileAccess(false);
        page.getSettings().setAllowContentAccess(false);
        page.getSettings().setMediaPlaybackRequiresUserGesture(false);
        page.setKeepScreenOn(true);
        page.setWebChromeClient(new WebChromeClient(){
            @Override public void onPermissionRequest(PermissionRequest r){
                if("https://appassets.androidplatform.net".equals(r.getOrigin().toString().replaceAll("/$","")) &&
                    checkSelfPermission(android.Manifest.permission.CAMERA)==android.content.pm.PackageManager.PERMISSION_GRANTED &&
                    java.util.Arrays.asList(r.getResources()).contains(PermissionRequest.RESOURCE_VIDEO_CAPTURE)){
                    r.grant(new String[]{PermissionRequest.RESOURCE_VIDEO_CAPTURE});
                } else r.deny();
            }
        });
        page.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return true; }
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                String url = r.getUrl().toString();
                String name = r.getUrl().getLastPathSegment();
                if (HOME.equals(url) || (("paho.js".equals(name) || "trust.js".equals(name) || "qr.js".equals(name) || "jsQR.js".equals(name) || "operations.js".equals(name))
                    && url.equals("https://appassets.androidplatform.net/" + name))) {
                    try { return new WebResourceResponse(name.endsWith(".js") ? "application/javascript" : "text/html", "utf-8", getAssets().open(name)); }
                    catch (IOException e) { throw new IllegalStateException(e); }
                }
                return new WebResourceResponse("text/plain", "utf-8", new ByteArrayInputStream(new byte[0]));
            }
        });
        setContentView(frame);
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
    private void updateSurface(){
        int surfaceColor = immersive ? 0xff000000 : darkSurface ? 0xff12181e : 0xfff5f8fa;
        frame.setBackgroundColor(surfaceColor);
        page.setBackgroundColor(surfaceColor);
        getWindow().setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(surfaceColor));
        int flags = immersive ? View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                : darkSurface ? 0 : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        getWindow().getDecorView().setSystemUiVisibility(flags);
    }
    public final class LocalLink {
        @JavascriptInterface public boolean systemDark(){return systemNight();}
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
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){
        super.onRequestPermissionsResult(code,permissions,results);
        if(code==17)page.evaluateJavascript(results.length>0 && results[0]==android.content.pm.PackageManager.PERMISSION_GRANTED?"beginScan()":"cameraDenied()",null);
    }
    @Override public void onBackPressed() {
        if (immersive) page.evaluateJavascript("backFromFullscreen()", null);
        else super.onBackPressed();
    }
    @Override public void onDestroy() {
        page.destroy();
        super.onDestroy();
    }
}
