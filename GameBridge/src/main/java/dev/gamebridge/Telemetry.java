package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.client.*;
import net.minecraft.client.gui.components.LerpingBossEvent;
import net.minecraft.client.resources.sounds.SoundInstance;
import net.minecraft.core.particles.ParticleOptions;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.neoforge.client.event.*;
import net.neoforged.neoforge.client.event.sound.*;
import net.neoforged.neoforge.common.NeoForge;
import static dev.gamebridge.Jsons.*;

public final class Telemetry {
    private static volatile Telemetry live;
    private final ClientView view;
    private final GameBridge bridge;
    private final ArrayDeque<JsonObject> history=new ArrayDeque<>();
    private final Map<String,Integer> sounds=new TreeMap<>(),particles=new TreeMap<>(),requests=new TreeMap<>(),submissions=new TreeMap<>();
    private final Map<SoundInstance,String> awaiting=new IdentityHashMap<>();
    private final Set<String> unavailable=new TreeSet<>();
    private final Map<String,Long> bars=new HashMap<>();
    private long seq,switchedAt=-1;
    private String current="none",selected="unknown",requested="unknown";
    private SoundInstance playingSource;
    private double fov,roll,delta,maxDelta;
    private volatile boolean record;
    private int particleSamples;
    private long bucket=-1;
    private int skipped;
    Telemetry(ClientView view,GameBridge bridge) {
        this.view=view;this.bridge=bridge; live=this;
        var bus=NeoForge.EVENT_BUS;
        bus.addListener(EventPriority.LOWEST,true,(SelectMusicEvent e)->{
            String original=e.getOriginalMusic()==null?"none":e.getOriginalMusic().getEvent().value().getLocation().toString();
            String next=e.getMusic()==null?"none":e.getMusic().getEvent().value().getLocation().toString();
            if(!original.equals(requested) || !next.equals(selected)){
                requested=original;selected=next;
                emit("music.request",obj("requested",original,"selected",next));
            }
        });
        bus.addListener(EventPriority.LOWEST,(PlaySoundEvent e)->{
            if(!record || e.getSound()==null) return;
            var sound=e.getSound();
            var id=sound.getLocation().toString();
            Minecraft.getInstance().execute(()->{
                if(!record || awaiting.size()>4096) return;
                requests.merge(id,1,Integer::sum);
                awaiting.put(sound,id);
            });
        });
        bus.addListener((PlaySoundSourceEvent e)->sound(e.getSound(),false));
        bus.addListener((PlayStreamingSourceEvent e)->sound(e.getSound(),true));
        bus.addListener(EventPriority.LOWEST,(ViewportEvent.ComputeFov e)-> fov=e.getFOV());
        bus.addListener(EventPriority.LOWEST,(ViewportEvent.ComputeCameraAngles e)-> {
            var c=e.getCamera();
            roll=e.getRoll();
            delta=Math.hypot(e.getPitch()-c.getXRot(),net.minecraft.util.Mth.wrapDegrees(e.getYaw()-c.getYRot()));
            maxDelta=Math.max(maxDelta,Math.hypot(delta,roll));
        });
        bus.addListener(EventPriority.LOWEST,(CustomizeGuiOverlayEvent.BossEventProgress e)->
            bars.put(e.getBossEvent().getId().toString(),view.frameNumber()+1));
    }
    private void sound(SoundInstance s,boolean stream){
        if(!record && s.getSource()!=net.minecraft.sounds.SoundSource.MUSIC) return;
        var mc=Minecraft.getInstance();
        var id=s.getLocation().toString();
        var row=obj("id",id,"volume",s.getVolume(),"source",lower(s.getSource()),"pos",List.of(s.getX(),s.getY(),s.getZ()),
                "pitch",s.getPitch(),"relative",s.isRelative(),"stream",stream,"sourceNs",Long.toString(System.nanoTime()));
        mc.execute(()->{
            if(s.getSource()==net.minecraft.sounds.SoundSource.MUSIC) playingSource=s;
            if(record && mc.level!=null){
                sounds.merge(id,1,Integer::sum);
                emit("sound",row);
            }
        });
    }
    public static void particle(ParticleOptions option,double x,double y,double z){
        var self=live;
        if(self==null || !self.record || !Minecraft.getInstance().isSameThread()) return;
        String type=BuiltInRegistries.PARTICLE_TYPE.getKey(option.getType()).toString();
        self.particles.merge(type,1,Integer::sum);
        if(self.view.frameNumber()!=self.bucket){self.bucket=self.view.frameNumber();self.particleSamples=0;}
        if(self.particleSamples++<32) self.emit("particle",obj("type",type,"pos",List.of(x,y,z)));
        else self.skipped++;
    }
    private void emit(String kind,JsonObject row){
        var mc=Minecraft.getInstance();
        if(!record || mc.level==null || mc.player==null || bridge.lab==null) return;
        row.addProperty("seq",++seq);
        row.addProperty("event","client."+kind);
        row.addProperty("dimension",mc.level.dimension().location().toString());
        row.addProperty("time",mc.level.getGameTime());
        row.addProperty("frame",view.frameNumber());
        history.addLast(row);
        if(history.size()>2048) history.removeFirst();
        view.observe("gamebridge",mc.player,row);
    }
    private Object field(Object source,String name){
        try{
            var f=source.getClass().getDeclaredField(name);f.setAccessible(true);return f.get(source);
        }catch(ReflectiveOperationException | RuntimeException ex){unavailable.add(name);return null;}
    }
    private String text(Object gui,String id){
        return field(gui,id) instanceof Component c?c.getString():"";
    }
    private boolean shown(Object gui,String id){return field(gui,id) instanceof Integer i && i>0;}
    void tick(Minecraft mc){
        if(bridge.lab==null) return;
        if(!awaiting.isEmpty()){
            awaiting.forEach((s,id)->{
                if(mc.getSoundManager().isActive(s)){
                    submissions.merge(id,1,Integer::sum);
                    emit("sound.active",obj("id",id,"volume",s.getVolume(),"pos",List.of(s.getX(),s.getY(),s.getZ()),"relative",s.isRelative()));
                }
            });
            awaiting.clear();
        }
        var track=field(mc.getMusicManager(),"currentMusic");
        String playing=track instanceof SoundInstance s && s==playingSource && mc.getSoundManager().isActive(s)?s.getLocation().toString():"none";
        if(!current.equals(playing)){
            var old=current;current=playing;switchedAt=mc.level.getGameTime();
            emit("music.changed",obj("from",old,"to",current,"requested",requested,"selected",selected));
        }
    }
    JsonObject read(Minecraft mc,JsonObject args,JsonObject server){
        String action=opt(args,"action","snapshot");
        check(Set.of("reset","snapshot","events","stop").contains(action),"Expected snapshot, events, reset or stop");
        if(action.equals("reset")){
            skipped=0;history.clear();sounds.clear();particles.clear();requests.clear();submissions.clear();awaiting.clear();maxDelta=0;seq=0;record=true;
            emit("music.baseline",obj("requested",requested,"selected",selected,"playing",current));
        }
        if(action.equals("stop"))record=false;
        long after=integer(args,"after",0,Integer.MAX_VALUE,0);
        var events=new JsonArray();
        String only=opt(args,"event","");
        int limit=integer(args,"limit",1,2048,128);
        for(var e:history) if(e.get("seq").getAsLong()>after && (only.isEmpty() || str(e,"event").equals(only))){
            events.add(e);if(events.size()>=limit) break;
        }
        var result=obj("recording",record,"frame",view.frameNumber(),"dimension",mc.level.dimension().location().toString(),
            "time",mc.level.getGameTime(),"events",events,"total",seq,"dropped",seq-history.size(),"skippedParticlePositions",skipped,
            "soundCounts",sounds,"soundRequests",requests,"soundActive",submissions,"particleCounts",particles);
        var cam=mc.gameRenderer.getMainCamera();
        var gui=mc.gui;
        var screen=mc.screen;
        var overlay=gui.getBossOverlay();
        var seen=new JsonArray();
        if(field(overlay,"events") instanceof Map<?,?> map) for(var value:map.values()) if(value instanceof LerpingBossEvent e){
            var id=e.getId().toString();
            seen.add(obj("id",id,"name",e.getName().getString(),"progress",e.getProgress(),"color",lower(e.getColor()),
                    "visible",!mc.options.hideGui && bars.getOrDefault(id,-3L)>=view.frameNumber()-1));
        }
        bars.entrySet().removeIf(e->e.getValue()<view.frameNumber()-120);
        result.add("bossBars",seen);
        result.add("camera",obj("pos",vec(cam.getPosition()),"yaw",cam.getYRot(),"pitch",cam.getXRot(),"roll",roll,
                "fov",fov,"settingFov",mc.options.fov().get(),"angleOffset",delta,"maxAngleOffset",maxDelta,
                "hurtTicks",mc.player.hurtTime,"shakeMeasure","viewport hook angular delta in degrees, excludes later matrix effects"));
        result.add("gui",obj("screen",screen==null?"game":screen.getClass().getName(),"screenTitle",screen==null?"":screen.getTitle().getString(),
               "hidden",mc.options.hideGui,"title",shown(gui,"titleTime")?text(gui,"title"):"",
               "subtitle",shown(gui,"titleTime")?text(gui,"subtitle"):"","tip",shown(gui,"overlayMessageTime")?text(gui,"overlayMessageString"):""));
        result.add("performance",obj("fps",mc.getFps(),"mspt",server.get("mspt"),"tps",server.get("tps"),
               "frozen",server.get("frozen"),"entities",server.get("entities"),"sampling",server.get("sampling")));
        var clock=mc.level.tickRateManager();
        result.add("clientClock",obj("frozen",clock.isFrozen(),"pendingSteps",clock.frozenTicksToRun(),
                "simulationRate",clock.tickrate(),"running",clock.runsNormally()));
        var track=field(mc.getMusicManager(),"currentMusic");
        result.addProperty("particles",lower(mc.options.particles().get()));
        result.add("music",obj("requested",requested,"selected",selected,"playing",current,"changedAtGameTime",switchedAt,
               "managerTrack",track instanceof SoundInstance s?s.getLocation().toString():"none",
               "sourceVerified",!current.equals("none"),
               "audio",server.get("audio"),"backend",System.getenv("ALSOFT_DRIVERS"),"devices",mc.getSoundManager().getAvailableSoundDevices()));
        result.add("unavailable",GSON.toJsonTree(unavailable));
        return result;
    }
}
