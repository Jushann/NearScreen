package org.nearscreen.controller;

import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.os.Build;
import org.json.JSONArray;
import org.json.JSONObject;

/** Local inventory only. The selected WebRTC/WebCodecs decoder is reported separately. */
final class CodecSupport {
    static final int[][] SIZES = {{640,360},{1280,720},{1920,1080},{2560,1440},{2560,1600},{3840,2160}};
    private static final String[] TYPES = {"video/avc","video/hevc","video/av01"};
    private static final String[] NAMES = {"h264","hevc","av1"};
    private static final int[] PROFILES = {MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline,
        MediaCodecInfo.CodecProfileLevel.HEVCProfileMain,MediaCodecInfo.CodecProfileLevel.AV1ProfileMain8};
    private String cached;

    synchronized String inventory() {
        if(cached!=null)return cached;
        JSONObject result=new JSONObject();
        if(Build.VERSION.SDK_INT<29)return "{}";
        for(MediaCodecInfo codec:new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()){
            if(codec.isEncoder() || !codec.isHardwareAccelerated() || codec.isAlias())continue;
            for(int i=0;i<TYPES.length;i++){
                if(result.has(NAMES[i]))continue;
                try{
                    MediaCodecInfo.CodecCapabilities caps=codec.getCapabilitiesForType(TYPES[i]);
                    boolean profile=false;
                    for(MediaCodecInfo.CodecProfileLevel p:caps.profileLevels)if(p.profile==PROFILES[i])profile=true;
                    if(!profile)continue;
                    MediaCodecInfo.VideoCapabilities video=caps.getVideoCapabilities();
                    JSONArray modes=new JSONArray();
                    for(int[] size:SIZES)for(int rotation=0;rotation<2;rotation++){
                        int w=size[rotation],h=size[1-rotation];
                        if(!video.isSizeSupported(w,h))continue;
                        int upper=Math.min(240,video.getSupportedFrameRatesFor(w,h).getUpper().intValue());
                        if(upper>=30 && video.areSizeAndRateSupported(w,h,upper))
                            modes.put(new JSONArray().put(w).put(h).put(upper));
                    }
                    if(modes.length()>0)result.put(NAMES[i],new JSONObject().put("hardware",true)
                        .put("profile",i==0?"baseline":"main").put("depth",8).put("modes",modes)
                        .put("decoder",codec.getName()));
                }catch(IllegalArgumentException | org.json.JSONException ignored){}
            }
        }
        cached=result.toString();
        return cached;
    }
}
