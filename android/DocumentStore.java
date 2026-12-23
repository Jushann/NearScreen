package org.nearscreen.controller;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import java.io.*;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.Locale;
import org.json.JSONObject;

/** Per-job digests and bounded private staging. Only a local SAF result supplies a destination. */
public final class DocumentStore {
    private static final long MAX=8L<<30;
    private final Activity owner;
    private final WebView page;
    private final File dir;
    private final HashMap<String,Job> jobs=new HashMap<>();
    private String selecting;
    private boolean closed;

    private static class Job {
        final MessageDigest hash;
        final long size;
        final boolean receive;
        File stage;
        OutputStream output;
        long offset;
        String digest;
        Job(long size,boolean receive) throws Exception {
            this.size=size;
            this.receive=receive;
            hash=MessageDigest.getInstance("SHA-256");
        }
        void dispose(){
            if(output!=null)try{output.close();}catch(IOException ignored){}
            if(stage!=null)stage.delete();
        }
    }

    DocumentStore(Activity owner,WebView page){
        this.owner=owner;
        this.page=page;
        dir=new File(owner.getCacheDir(),"transfer-v2");
        dir.mkdirs();
        File[] stale=dir.listFiles();
        if(stale!=null)for(File file:stale)if(file.getName().matches("ns-.*\\.part"))file.delete();
    }
    @JavascriptInterface public synchronized boolean begin(String id,boolean receive,String length){
        Job j=null;
        try{
            long size=Long.parseLong(length);
            if(closed||!id.matches("[0-9a-f]{32}")||size<0||size>MAX)return false;
            Job old=jobs.get(id);
            if(old!=null)return old.receive==receive&&old.size==size;
            if(jobs.size()>=32)return false;
            j=new Job(size,receive);
            if(receive){
                if(dir.getUsableSpace()<size+1048576)return false;
                j.stage=File.createTempFile("ns-",".part",dir);
                j.output=new BufferedOutputStream(new FileOutputStream(j.stage),65536);
            }
            jobs.put(id,j);
            return true;
        }catch(Exception e){if(j!=null)j.dispose();return false;}
    }
    @JavascriptInterface public synchronized boolean block(String id,String position,String encoded){
        Job j=jobs.get(id);
        if(j==null||j.digest!=null||!Long.toString(j.offset).equals(position)||encoded.length()>43692)return false;
        try{
            byte[] b=Base64.decode(encoded,Base64.NO_WRAP);
            if(b.length==0||b.length>32768||j.offset+b.length>j.size)return false;
            if(j.receive)j.output.write(b);
            j.hash.update(b);
            j.offset+=b.length;
            return true;
        }catch(Exception e){return false;}
    }
    @JavascriptInterface public synchronized String hash(String id){
        Job j=jobs.get(id);
        if(j==null||j.offset!=j.size)return "";
        if(j.digest!=null)return j.digest;
        try{
            if(j.receive){j.output.close();j.output=null;}
            StringBuilder s=new StringBuilder();
            for(byte b:j.hash.digest())s.append(String.format(Locale.ROOT,"%02x",b&255));
            j.digest=s.toString();
            return j.digest;
        }catch(IOException e){return "";}
    }
    @JavascriptInterface public synchronized void discard(String id){
        Job j=jobs.remove(id);
        if(j!=null)j.dispose();
    }
    @JavascriptInterface public synchronized boolean save(String id,String name){
        Job j=jobs.get(id);
        if(j==null||!j.receive||j.digest==null||selecting!=null||name.contains("/")||name.contains("\\")||name.length()>180)return false;
        selecting=id;
        owner.runOnUiThread(()->{
            try{
                Intent create=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE,name);
                owner.startActivityForResult(create,23);
            }catch(RuntimeException e){target(null);}
        });
        return true;
    }
    synchronized void target(Uri uri){
        final String id=selecting;
        final Job j=jobs.get(id);
        if(j==null){selecting=null;return;}
        new Thread(()->{
            boolean saved=false;
            if(uri!=null&&"content".equals(uri.getScheme())){
                try(InputStream in=new FileInputStream(j.stage);
                    OutputStream out=owner.getContentResolver().openOutputStream(uri,"wt")){
                    MessageDigest verify=MessageDigest.getInstance("SHA-256");
                    byte[] bytes=new byte[65536];
                    int n;
                    while((n=in.read(bytes))!=-1){
                        verify.update(bytes,0,n);
                        out.write(bytes,0,n);
                    }
                    out.flush();
                    StringBuilder s=new StringBuilder();
                    for(byte b:verify.digest())s.append(String.format(Locale.ROOT,"%02x",b&255));
                    saved=j.digest.contentEquals(s);
                }catch(Exception ignored){saved=false;}
            }
            synchronized(this){selecting=null;if(saved)discard(id);}
            final boolean ok=saved;
            owner.runOnUiThread(()->{
                if(!owner.isDestroyed())page.evaluateJavascript("window.fileSaved?.("+JSONObject.quote(id)+","+ok+")",null);
            });
        },"near-export").start();
    }
    synchronized void close(){
        closed=true;
        for(Job j:jobs.values())j.dispose();
        jobs.clear();
    }
}
