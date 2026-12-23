package org.nearscreen.controller;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;

/** Android clipboard access is scoped to the foreground activity and current session. */
public final class TextSync implements ClipboardManager.OnPrimaryClipChangedListener {
    private final Activity activity;
    private final WebView page;
    private final ClipboardManager manager;
    private volatile String session="";
    private boolean watch;
    TextSync(Activity owner, WebView page){
        this.activity=owner;
        this.page=page;
        manager=owner.getSystemService(ClipboardManager.class);
    }
    void stop(){
        session="";
        if(watch)manager.removePrimaryClipChangedListener(this);
        watch=false;
    }
    @JavascriptInterface public void enable(String token, boolean outbound){
        session=token;
        activity.runOnUiThread(()->{
            if(activity.isDestroyed()||!session.equals(token))return;
            if(watch)manager.removePrimaryClipChangedListener(this);
            watch=outbound&&!token.isEmpty();
            if(watch)manager.addPrimaryClipChangedListener(this);
        });
    }
    @Override public void onPrimaryClipChanged(){read(false);}
    @JavascriptInterface public void send(){activity.runOnUiThread(()->read(true));}
    private void read(boolean manual){
        if(!watch||!activity.hasWindowFocus()||session.isEmpty())return;
        String text=null;
        try{
            ClipDescription desc=manager.getPrimaryClipDescription();
            if(desc!=null && (android.os.Build.VERSION.SDK_INT<24 || desc.getExtras()==null ||
               !desc.getExtras().getBoolean("android.content.extra.IS_SENSITIVE",false))){
                ClipData c=manager.getPrimaryClip();
                if(c!=null&&c.getItemCount()==1&&c.getItemAt(0).getText()!=null){
                    String candidate=c.getItemAt(0).getText().toString();
                    if(candidate.getBytes(StandardCharsets.UTF_8).length<=8192)text=candidate;
                }
            }
        }catch(SecurityException ignored){}
        if(text!=null||manual)page.evaluateJavascript("window.clipChanged?.("+JSONObject.quote(session)+","+
            JSONObject.quote(text==null?"":text)+","+manual+")",null);
    }
    @JavascriptInterface public void put(String token,String id,String text){
        activity.runOnUiThread(()->{
            if(!session.equals(token)||token.isEmpty()||activity.isDestroyed())return;
            boolean ok=false;
            if(activity.hasWindowFocus() && text.getBytes(StandardCharsets.UTF_8).length<=8192){
                try{manager.setPrimaryClip(ClipData.newPlainText("NearScreen",text));ok=true;}
                catch(SecurityException ignored){}
            }
            page.evaluateJavascript("window.clipResult?.("+JSONObject.quote(token)+","+JSONObject.quote(id)+","+ok+")",null);
        });
    }
}
