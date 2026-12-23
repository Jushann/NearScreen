package org.nearscreen.controller;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.webkit.WebResourceResponse;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Locale;
import java.util.concurrent.ArrayBlockingQueue;

/** A single cable session. Only adbd may open the one-time local socket. */
final class UsbControl {
    interface Events { void event(UsbControl source, String kind, int sequence); }
    interface Extension { void receive(UsbControl source, String payload); }
    private final Extension extension;
    private final HdrOutput hdr;
    final String code=String.format(Locale.ROOT,"%08d",new SecureRandom().nextInt(100000000));
    private final Events events;
    private final ArrayBlockingQueue<String> outgoing=new ArrayBlockingQueue<>(128);
    private volatile LocalServerSocket server;
    private volatile LocalSocket socket;
    private volatile Thread sender;
    private volatile boolean closed;
    private byte[] jpeg;
    private volatile long lastPacket;
    boolean videoStalled(){
        long last=lastPacket;
        return closed || (last!=0 && android.os.SystemClock.elapsedRealtime()-last>10000);
    }
    private int sequence;
    private final PipedInputStream videoInput = new PipedInputStream(256 * 1024);
    private PipedOutputStream videoOutput;
    private boolean streamOpened;
    private volatile boolean discardVideo;
    synchronized WebResourceResponse stream(){
        if(closed || streamOpened)return null;
        streamOpened=true;
        WebResourceResponse response=new WebResourceResponse("application/octet-stream",null,videoInput);
        response.setResponseHeaders(java.util.Collections.singletonMap("Cache-Control","no-store"));
        return response;
    }
    UsbControl(Events events,Extension extension,HdrOutput hdr){this.hdr=hdr;this.events=events;this.extension=extension;}
    void start(){new Thread(this::receive,"USB desktop").start();}
    synchronized WebResourceResponse image(int id){
        if(closed || id!=sequence || jpeg==null)return null;
        WebResourceResponse r=new WebResourceResponse("image/jpeg",null,new ByteArrayInputStream(jpeg));
        r.setResponseHeaders(java.util.Collections.singletonMap("Cache-Control","no-store"));
        return r;
    }
    void send(String line){
        if(line.equals("{\"type\":\"usbJpeg\"}")){
            discardVideo=true;
            try{videoInput.close();}catch(IOException ignored){}
        }
        if(!closed && line.length()<=8192 && line.indexOf('\n')<0 && !outgoing.offer(line))close();
    }
    private void receive(){
        try(LocalServerSocket listener=new LocalServerSocket("nearscreen.usb."+code)){
            server=listener;if(closed)return;
            events.event(this,"ready",0);
            LocalSocket client;
            while(true){
                client=listener.accept();
                int uid=client.getPeerCredentials().getUid();
                if(uid==0 || uid==2000)break;
                client.close();
            }
            try(LocalSocket peer=client){
                socket=peer;if(closed)return;
                OutputStream out=peer.getOutputStream();
                out.write("NearScreenUSB1\n".getBytes(StandardCharsets.US_ASCII));
                sender=new Thread(()->{
                    try{while(!closed)out.write((outgoing.take()+"\n").getBytes(StandardCharsets.UTF_8));}
                    catch(IOException | InterruptedException ignored){try{peer.close();}catch(IOException ignoredClose){}}
                },"USB input");sender.start();
                DataInputStream in=new DataInputStream(peer.getInputStream());
                videoOutput=new PipedOutputStream(videoInput);
                DataOutputStream video=new DataOutputStream(videoOutput);
                while(!closed){
                    int n=in.readInt();
                    if(n == -2002){
                        int length=in.readInt();
                        if(length<31||length>24606)throw new IOException();
                        byte[] data=new byte[length];in.readFully(data);lastPacket=android.os.SystemClock.elapsedRealtime();
                        hdr.cable(data);
                        continue;
                    }
                    if(n == -2001){
                        int length=in.readInt();
                        if(length<=0 || length>65536)throw new IOException();
                        byte[] payload=new byte[length];in.readFully(payload);
                        extension.receive(this,new String(payload,StandardCharsets.UTF_8));
                        continue;
                    }
                    if(n == -2000){
                        int size=in.readInt();
                        if(size<2 || size>4*1024*1024)throw new IOException();
                        byte[] unit=new byte[size];in.readFully(unit);lastPacket=android.os.SystemClock.elapsedRealtime();
                        if(!discardVideo){
                            try{video.writeInt(size);video.write(unit);video.flush();}
                            catch(IOException failure){if(!discardVideo)throw failure;}
                        }
                        continue;
                    }
                    if(n < 0 && n >= -1264){events.event(this,"settings",-n);continue;}
                    if(n<=0 || n>4*1024*1024)throw new IOException();
                    byte[] bytes=new byte[n];in.readFully(bytes);lastPacket=android.os.SystemClock.elapsedRealtime();
                    synchronized(this){jpeg=bytes;++sequence;}
                    events.event(this,"frame",sequence);
                }
            }
        }catch(IOException ignored){}finally{close();events.event(this,"end",0);}
    }
    void close(){
        closed=true;
        try{videoInput.close();if(videoOutput!=null)videoOutput.close();}catch(IOException ignored){}
        if(sender!=null)sender.interrupt();
        try{if(socket!=null)socket.close();}catch(IOException ignored){}
        if(server!=null){
            try{android.system.Os.shutdown(server.getFileDescriptor(),android.system.OsConstants.SHUT_RDWR);}catch(Exception ignored){}
            try{server.close();}catch(IOException ignored){}
        }
    }
}
