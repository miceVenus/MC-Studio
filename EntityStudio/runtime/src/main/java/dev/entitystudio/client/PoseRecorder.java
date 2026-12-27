package dev.entitystudio.client;

import com.google.gson.Gson;
import java.util.*;
import net.minecraft.client.model.geom.ModelPart;

/** Opt-in adapter. Call after setupAnim on the client, once per desired tick. No disk or network access. */
public final class PoseRecorder {
    private record Frame(int tick,Map<String,float[]> parts){}
    private record Capture(String format,Map<String,float[]> rest,List<Frame> frames){}
    private final Map<String,float[]> rest;
    private final List<Frame> frames=new ArrayList<>();

    public static Map<String,float[]> read(Map<String,ModelPart> parts){
        Map<String,float[]> values=new LinkedHashMap<>();
        parts.forEach((k,p)->values.put(k,new float[]{p.x,p.y,p.z,p.xRot,p.yRot,p.zRot,p.xScale,p.yScale,p.zScale}));
        return values;
    }
    private static Map<String,float[]> copy(Map<String,float[]> values){
        if(values.isEmpty()||values.size()>512)throw new IllegalArgumentException("Expected 1..512 bones");
        Map<String,float[]> out=new LinkedHashMap<>();
        values.forEach((k,v)->{
            if(v.length!=9)throw new IllegalArgumentException("Use XYZ, rotations in radians and scale");
            for(float n:v)if(!Float.isFinite(n))throw new IllegalArgumentException("Nonfinite transform");
            out.put(k,v.clone());
        });
        return out;
    }
    public PoseRecorder(Map<String,float[]> bindPose){rest=copy(bindPose);}
    public void sample(int tick,Map<String,float[]> values){
        if(!values.keySet().equals(rest.keySet()) || tick>1200 ||
                (frames.isEmpty()?tick!=0:tick<=frames.getLast().tick()))
            throw new IllegalArgumentException("Use the same bone names, starting at zero with strictly increasing ticks");
        frames.add(new Frame(tick,copy(values)));
    }
    public String json(){
        if(frames.isEmpty()||frames.getLast().tick()<2)throw new IllegalStateException("Capture too short");
        return new Gson().toJson(new Capture("entitystudio.capture/1",rest,frames));
    }
}
