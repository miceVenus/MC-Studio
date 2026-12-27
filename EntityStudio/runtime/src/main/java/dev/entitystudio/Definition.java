package dev.entitystudio;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.level.ServerLevelAccessor;

/** Immutable authoring values, packaged by the Python compiler. No editor code in game. */
public record Definition(String id,String revision,int atlas,Body body,Behavior behavior,Attack attack,Spawn spawn,Boss boss,
                         Bone[] bones, Map<String,Clip> clips,Map<String,Socket> sockets,
                         Map<String,Volume> volumes, Map<String,List<Cue>> timelines, Visual visual) {
    public record Visual(Map<String,List<String>> groups,Tier[] tiers,Piece[] pieces) {}
    public record Tier(double distance,int hz) {}
    public record Piece(String source,int index,String bone,float[] center,int[] faces,int glow) {}
    public record Body(float width,float height,float eye,float health,float armor,float speed,float range,
                       float knockback,int xp) {}
    public record Behavior(String temper,boolean wander,boolean look) {}
    public record Boss(String activation,float threshold,Rage rage) {}
    public record Rage(int hit,int recovery,int cooldown,float damage,float radius) {}
    public record Attack(String clip,int hit,int cooldown,float radius,float reach,float vertical,
                         float damage,float knockback,boolean lineOfSight) {}
    public record Altar(String center,String arms,String offer) {}
    public record Spawn(List<String> biomes,List<String> surface,int from,int to,Altar altar) {
        boolean permits(ServerLevelAccessor level,BlockPos feet) {
            long t=Math.floorMod(level.getLevelData().getDayTime(),24000);
            boolean time=from<=to ? t>=from && t<=to : t>=from || t<=to;
            return time && surface.contains(BuiltInRegistries.BLOCK.getKey(
                    level.getBlockState(feet.below()).getBlock()).toString())
                    && level.getFluidState(feet).isEmpty();
        }
    }
    public record Clip(int length,boolean loop,Map<String,float[][]> tracks,String curve,Map<String,Molang.Driver[]> drivers) {}
    public record Bone(String name,String parent,float[] pivot,float[] rotate,Box[] boxes) {}
    public record Box(float[] center,float[] size,int[] uv,int[] uvSize) {}
    public record Socket(String bone,float[] offset,float[] rotate) {}
    public record Volume(String kind,String role,String socket,float[] size,float radius,float length,float height,
                         float angle,int history,int samples,String clip,Integer start,Integer end,boolean useAttackRadius) {
        public Volume atRadius(float r) {
            return useAttackRadius?new Volume(kind,role,socket,size,r*16,length,height,angle,history,samples,clip,start,end,true):this;
        }
        public boolean active(String move,double time) {
            return (clip==null || clip.equals(move)) && (start==null || time>=start) && (end==null || time<=end);
        }
    }
    public record Cue(String id,String track,String action,int tick,String socket,String volume,JsonObject payload) {}
    public List<Cue> cues(String name) {return timelines.getOrDefault(name,List.of());}
    public Cue combat(String name,String action) {
        for (var cue:cues(name))
            if (cue.track().equals("combat") && cue.action().equals(action)) return cue;
        return null;
    }

    public String key() {return id.substring(id.indexOf(':')+1);}
    public int duration() {return clips.get(attack.clip()).length();}
    public static <T>T resource(String name,Class<T> type) {
        try (var input=Definition.class.getResourceAsStream("/entitystudio/"+name+".json")) {
            if (input==null) throw new IllegalStateException("Missing EntityStudio definition "+name);
            return new Gson().fromJson(new InputStreamReader(input,StandardCharsets.UTF_8),type);
        } catch(IOException ex) {throw new UncheckedIOException(ex);}
    }
}
