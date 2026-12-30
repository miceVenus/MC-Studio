package dev.entitystudio.client;

import java.util.*;
import java.util.function.Consumer;

/** A fresh request for one draw. No entity or model is retained by the host callback. */
public final class Frame {
    private final Set<String> bones,clips;
    private final Map<String,List<String>> groups;
    final Set<String> hidden=new HashSet<>();
    String clip,texture;
    double tick;
    Float flip;
    Integer light;
    boolean glow=true,full,throttle;
    /** Called only after the base mesh has been submitted. A null clip means automatic motion. */
    public record Draw(int lod, String clip, Double poseTick, int packedLight, boolean reused) {}
    private Consumer<Draw> listener;
    private boolean reused;
    private double cachedTick;
    public Frame onBaseDraw(Consumer<Draw> listener) {
        this.listener=Objects.requireNonNull(listener);
        return this;
    }
    void reusePose(double time) {reused=true;cachedTick=time;}
    void submitted(int lod,int light) {
        if(listener==null)return;
        var callback=listener;
        listener=null;
        callback.accept(new Draw(lod,clip,clip==null?null:Double.valueOf(reused?cachedTick:tick),light,reused));
    }
    Frame(Set<String> bones,Set<String> clips,Map<String,List<String>> groups) {
        this.bones=bones;this.clips=clips;this.groups=groups;
    }
    public Frame playAt(String name,double absoluteTick) {
        if(!clips.contains(name)||!Double.isFinite(absoluteTick)||absoluteTick<0)
            throw new IllegalArgumentException("Invalid clip or tick "+name);
        clip=name;tick=absoluteTick;
        return this;
    }
    public Frame visible(String name,boolean show) {
        var group=groups.get(name);
        if(group!=null) for(String member:group) set(member,show);
        else set(name,show);
        return this;
    }
    private void set(String name,boolean show) {
        if(!bones.contains(name))throw new IllegalArgumentException("Unknown bone or group "+name);
        if(show)hidden.remove(name);else hidden.add(name);
    }
    public Frame deathFlip(boolean vanilla){flip=vanilla?null:0f;return this;}
    public Frame flipDegrees(float degrees){
        if(!Float.isFinite(degrees))throw new IllegalArgumentException("Invalid flip");
        flip=degrees;return this;
    }
    public Frame glow(boolean enabled){glow=enabled;return this;}
    public Frame texture(String id){texture=id;return this;}
    public Frame packedLight(int value){light=value;return this;}
    public Frame fullDetail(){full=true;return this;}
    /** Exact host poses otherwise bypass the distant animation cache. */
    public Frame allowLodCadence(){throttle=true;return this;}
}
