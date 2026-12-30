package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import java.nio.file.*;
import java.io.*;
import net.minecraft.world.entity.*;
import net.minecraft.world.entity.projectile.Projectile;
import net.minecraft.world.phys.*;
import net.minecraft.core.registries.BuiltInRegistries;
import net.neoforged.neoforge.event.PlayLevelSoundEvent;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.common.damagesource.DamageContainer;
import net.neoforged.neoforge.event.entity.*;
import net.neoforged.neoforge.event.entity.living.*;
import static dev.gamebridge.Jsons.*;

final class Trace {
    private final Lab lab;
    private final Deque<JsonObject> rows=new ArrayDeque<>();
    private long seq,zero;
    volatile String scope;
    volatile Set<String> captureEvents=Set.of();
    volatile int captureLimit;
    long sequence(){return scope==null?0:seq;}
    long caseTick(){return scope==null?lab.time():lab.time()-zero;}
    private int frequency;
    private BufferedWriter out;
    private String failure;
    private final Map<UUID,String> previousTargets=new HashMap<>();
    private final Map<UUID,Deque<Float>> beforeDamage=new HashMap<>();
    boolean inputTick;
    boolean active() {return out!=null && failure==null;}
    private static final int WINDOW=2048;

    Trace(Lab lab) {this.lab=lab;}
    private static Trace forEntity(GameBridge bridge,Entity e) {
        Lab lab=bridge.lab;
        if (lab==null || lab.trace.out==null || lab.level!=e.level() || !lab.level.getServer().isSameThread()) return null;
        if (lab.trace.includes(e) || bridge.watches(e)) return lab.trace;
        return null;
    }
    String owner(Entity e){return lab.key(e);}
    boolean includes(Entity e){
        return lab.level==e.level() && (e==lab.observer || lab.actors.containsValue(e) ||
                e.position().distanceToSqr(ORIGIN)<32*32 || e.distanceToSqr(lab.observer)<32*32);
    }
    static void subscribe(GameBridge bridge) {
        var bus=NeoForge.EVENT_BUS;
        bus.addListener(EventPriority.HIGHEST,(LivingDamageEvent.Pre e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("damage.pre",e.getEntity(),obj("amount",e.getNewDamage()));
            if (t!=null) t.beforeDamage.computeIfAbsent(e.getEntity().getUUID(),id->new ArrayDeque<>())
                    .push(e.getEntity().getHealth());
        });
        bus.addListener(EventPriority.LOWEST,(LivingDamageEvent.Pre e)->{
            var t=forEntity(bridge,e.getEntity());
            if(t!=null)t.record("damage.pre_final",e.getEntity(),obj("amount",e.getNewDamage()));
        });
        bus.addListener((LivingDamageEvent.Post e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t==null) return;
            var reductions=new JsonObject();
            for (var kind: DamageContainer.Reduction.values()) reductions.addProperty(lower(kind),e.getReduction(kind));
            var stack=t.beforeDamage.get(e.getEntity().getUUID());
            var before=stack==null?null:stack.poll();
            float current=e.getEntity().getHealth();
            t.record("damage",e.getEntity(),obj("original",e.getOriginalDamage(),"amount",e.getNewDamage(),
                "hpBefore",before,"hp",current,"lost",before!=null?Math.max(0,before-current):null,
                "blocked",e.getBlockedDamage(),"reductions",reductions,
                "source",t.lab.key(e.getSource().getEntity()),
                "sourceUUID",e.getSource().getEntity()==null?null:e.getSource().getEntity().getStringUUID(),
                "kind",e.getSource().getMsgId()));
        });
        bus.addListener(EventPriority.LOWEST,true,(LivingIncomingDamageEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("incoming",e.getEntity(),obj("amount",e.getOriginalAmount(),"modified",e.getAmount(),"source",t.lab.key(e.getSource().getEntity()),
                    "cancelled",e.isCanceled()));
        });
        bus.addListener((LivingHealEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("heal_attempt",e.getEntity(),obj("amount",e.getAmount()));
        });
        bus.addListener((LivingDeathEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("death",e.getEntity(),obj("source",t.lab.key(e.getSource().getEntity())));
        });
        bus.addListener(EventPriority.LOWEST,(LivingChangeTargetEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t==null) return;
            var key=t.lab.key(e.getNewAboutToBeSetTarget());
            if (!key.equals(t.previousTargets.put(e.getEntity().getUUID(),key)))
                t.record("target",e.getEntity(),obj("target",key));
        });
        bus.addListener(EventPriority.LOWEST,true,(LivingShieldBlockEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null && (e.getOriginalBlock() || e.getBlocked())) t.record("shield",e.getEntity(),
                    obj("amount",e.getBlockedDamage(),"blocked",e.getBlocked(),"cancelled",e.isCanceled()));
        });
        bus.addListener((MobEffectEvent.Added e)->{
            var t=forEntity(bridge,e.getEntity());
            var effect=e.getEffectInstance();
            if (t!=null) t.record("effect.add",e.getEntity(),obj("type",effect.getEffect().getRegisteredName(),
                    "duration",effect.getDuration(),"level",effect.getAmplifier()+1));
        });
        bus.addListener((MobEffectEvent.Remove e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("effect.remove",e.getEntity(),obj("type",e.getEffect().getRegisteredName()));
        });
        bus.addListener((MobEffectEvent.Expired e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null && e.getEffectInstance()!=null)
                t.record("effect.expire",e.getEntity(),obj("type",e.getEffectInstance().getEffect().getRegisteredName()));
        });
        bus.addListener(EventPriority.LOWEST,true,(ProjectileImpactEvent e)->{
            var t=forEntity(bridge,e.getProjectile());
            if (t==null) return;
            var ray=e.getRayTraceResult();
            t.record("projectile.impact",e.getProjectile(),obj("pos",relative(ray.getLocation()),
                    "target",ray instanceof EntityHitResult hit?t.lab.key(hit.getEntity()):lower(ray.getType()),
                    "owner",t.lab.key(e.getProjectile().getOwner()),"cancelled",e.isCanceled()));
        });
        bus.addListener(EventPriority.LOWEST,true,(PlayLevelSoundEvent e)->{
            var lab=bridge.lab;
            if (lab==null || lab.level!=e.getLevel() || !lab.level.getServer().isSameThread()
                    || !lab.trace.active() || e.getSound()==null) return;
            Entity source=e instanceof PlayLevelSoundEvent.AtEntity by?by.getEntity():null;
            Vec3 pos=e instanceof PlayLevelSoundEvent.AtPosition at?at.getPosition():source!=null?source.position():null;
            if (pos!=null && pos.distanceToSqr(ORIGIN)<32*32) lab.trace.record("sound",source,obj(
                    "pos",relative(pos),"sound",e.getSound().value().getLocation().toString(),
                    "volume",e.getNewVolume(),"pitch",e.getNewPitch(),"cancelled",e.isCanceled()));
        });
        bus.addListener((EntityJoinLevelEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("join",e.getEntity(),obj("type",Lab.type(e.getEntity()),"pos",relative(e.getEntity().position())));
        });
        bus.addListener((EntityLeaveLevelEvent e)->{
            var t=forEntity(bridge,e.getEntity());
            if (t!=null) t.record("leave",e.getEntity(),obj("type",Lab.type(e.getEntity())));
        });
    }
    void clear() {
        if(lab.take!=null)lab.take.close();
        DamageProbe.end();
        scope=null;
        captureEvents=Set.of();
        if (out!=null) {
            try {out.close();} catch(IOException e) { failure=e.toString(); }
            out=null;
        }
        rows.clear();
        previousTargets.clear();
        beforeDamage.clear();
    }
    JsonObject start(JsonObject args) throws IOException {
        if (flag(args,"stop",false)) {
            lab.bridge.collect();
            clear();
            check(failure==null,"Trace could not be written: "+failure);
            return obj("stopped",true,"total",seq);
        }
        int freq=integer(args,"every",0,200,1);
        int limit=integer(args,"captureLimit",1,180,48);
        var events=new HashSet<String>();
        if (args.has("captureEvents")) {
            for (var key:args.getAsJsonArray("captureEvents")) {
                var name=key.getAsString();
                check(name.matches("(vfx|client)\\.[a-zA-Z0-9_.-]{1,64}"),"Expected client or vfx event name");
                events.add(name);
            }
        }
        var file=lab.bridge.io.resolve(label(args,"name")+".jsonl");
        check(!Files.exists(file),"Trace name already used");
        clear();
        failure=null;frequency=freq;seq=0;zero=lab.time();
        out=Files.newBufferedWriter(file,StandardOpenOption.CREATE_NEW);
        captureLimit=limit;
        captureEvents=Set.copyOf(events);
        scope=UUID.randomUUID().toString();
        DamageProbe.begin(this);
        record("begin",null,lab.status());
        if (freq>0) sample();
        return obj("file",file.toString(),"zero",zero,"every",freq,"traceId",scope,"context",lab.context());
    }
    void custom(Entity e,JsonObject data) {
        if (out!=null) record(str(data,"event"),e,data);
    }
    void record(String event,Entity e,JsonObject data) {
        append(event,e,data,false);
    }
    void recordClient(String event,Entity e,JsonObject data) {
        append(event,e,data,true);
    }
    private void append(String event,Entity e,JsonObject data,boolean client) {
        if (out==null || failure!=null) return;
        if(e!=null)DamageProbe.tag(e,data);
        int advance=inputTick?1:0;
        var row=obj("seq",++seq,"tick",lab.time()-zero+advance,"gameTime",lab.level.getGameTime()+advance,
                "event",event,"actor",lab.key(e),"uuid",e==null?null:e.getStringUUID(),"data",data,
                "session",str(lab.bridge.config,"session"),"world",lab.bridge.world,"traceId",scope,
                "dimension",lab.level.dimension().location().toString(),"monotonicNs",Long.toString(System.nanoTime()));
        lab.bridge.watch(row,e,client);
        rows.addLast(row);
        if (rows.size()>WINDOW) rows.removeFirst();
        try {
            out.write(GSON.toJson(row));out.newLine();
            if (seq%20==0 || !event.equals("sample")) out.flush();
        } catch(IOException ex) { failure=ex.toString(); }
    }
    void sample() {
        if (out==null || frequency<1 || (lab.time()-zero)%frequency!=0) return;
        var projectiles=new JsonArray();
        var nearby=lab.level.getEntities(lab.observer,new AABB(ORIGIN,ORIGIN).inflate(32));
        for (var e:nearby) if (e instanceof Projectile p) projectiles.add(obj("id",p.getStringUUID(),"type",Lab.type(e),
                "pos",relative(e.position()),"velocity",vec(e.getDeltaMovement()),"owner",lab.key(p.getOwner())));
        record("sample",null,obj("actors",lab.snapshot(),"fps",lab.bridge.view.fps,"nearby",nearby.size(),
                "projectiles",projectiles,
                "mspt",lab.level.getServer().getAverageTickTimeNanos()/1e6));
    }
    JsonObject page(JsonObject args) {
        check(failure==null,"Trace failure: "+failure);
        int after=integer(args,"after",0,Integer.MAX_VALUE,0);
        int limit=integer(args,"limit",1,2048,256);
        var result=new JsonArray();
        for (var row:rows) {
            if (row.get("seq").getAsLong()<=after) continue;
            if (args.has("event") && !str(row,"event").equals(str(args,"event"))) continue;
            result.add(row);
            if (result.size()==limit) break;
        }
        return obj("rows",result,"total",seq,"droppedFromWindow",Math.max(0,seq-WINDOW));
    }
}
