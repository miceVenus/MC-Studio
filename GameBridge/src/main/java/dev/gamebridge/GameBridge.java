package dev.gamebridge;

import com.google.gson.*;
import com.mojang.logging.LogUtils;
import java.nio.file.*;
import java.util.*;
import java.util.function.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ArrayBlockingQueue;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.InterModComms;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.InterModProcessEvent;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.tick.ServerTickEvent;
import net.neoforged.neoforge.event.server.ServerStartedEvent;
import org.slf4j.Logger;
import static dev.gamebridge.Jsons.*;

/** Only the local integrated server of an explicitly opted-in sandbox may run commands. */
@Mod(value="gamebridge",dist=Dist.CLIENT)
public final class GameBridge {
    static final Logger LOG=LogUtils.getLogger();
    final Map<String,BiFunction<Entity,JsonObject,JsonObject>> plugins=new ConcurrentHashMap<>();
    final Map<String,BiFunction<Entity,JsonObject,JsonObject>> clientPlugins=new ConcurrentHashMap<>();
    final Map<String,JsonObject> descriptions=new ConcurrentHashMap<>();
    private record Observation(String trace,String plugin,JsonObject data) {}
    private final ArrayBlockingQueue<Observation> pending=new ArrayBlockingQueue<>(8192);
    private final java.util.concurrent.atomic.AtomicInteger lost=new java.util.concurrent.atomic.AtomicInteger();
    Path io;
    String world;
    JsonObject config;
    ClientView view;
    volatile Lab lab;
    private long untilTick;
    private String stepping;
    private boolean continuous;
    private final Map<Integer,JsonObject> inputs=new TreeMap<>();
    private int stepSize;
    private final Set<String> stopOn = new HashSet<>();
    private JsonObject matched;
    private int readyAge;
    private boolean stopping;
    private final ArrayDeque<Long> ticks=new ArrayDeque<>();
    double tps(){return ticks.size()<2?0:(ticks.size()-1)*1e9/(ticks.getLast()-ticks.getFirst());}

    public GameBridge(IEventBus bus) {
        String token=System.getProperty("gamebridge.session","");
        if (!token.matches("[0-9a-f]{32}")) return;
        try {
            var here=Path.of("").toRealPath();
            config=JsonParser.parseString(Files.readString(here.resolve("instance.json"))).getAsJsonObject();
            String id=str(config,"id");
            if (!token.equals(str(config,"session")) || !id.matches("[0-9a-f]{16}") ||
                    !id.equals(here.getFileName().toString())) return;
            io=here.resolve(".bridge").resolve(token);
            if (!Files.isDirectory(io.resolve("shots")) || !io.toRealPath().startsWith(here)) return;
            String savedId=opt(config,"worldId",id);
            if(!savedId.matches("[0-9a-f]{16}")) return;
            world="GB_"+savedId;
        } catch(Exception ex) {
            LOG.warn("No GameBridge test marker, bridge disabled",ex);
            return;
        }
        view=new ClientView(this);
        bus.addListener(this::plugins);
        NeoForge.EVENT_BUS.addListener(this::serverTick);
        NeoForge.EVENT_BUS.addListener(this::beforeTick);
        NeoForge.EVENT_BUS.addListener(this::restore);
        NeoForge.EVENT_BUS.addListener(this::actorJoin);
        Trace.subscribe(this);
        LOG.info("GameBridge active for isolated level {}",world);
    }

    // Dimension arrival and chunk entity deserialization need not happen in the same tick.
    private void actorJoin(net.neoforged.neoforge.event.entity.EntityJoinLevelEvent event) {
        var current=lab;
        if (current==null || current.level!=event.getLevel() || !current.level.getServer().isSameThread()) return;
        Entity actor=event.getEntity();
        for(String tag:actor.getTags()) if(tag.startsWith("gb.actor."))
            current.actors.compute(tag.substring(9),(key,old)->old==null || old.isRemoved()?actor:old);
    }

    @SuppressWarnings("unchecked")
    private void plugins(InterModProcessEvent event) {
        InterModComms.getMessages("gamebridge", Set.of("lab.v1","lab.client.v1","lab.capabilities.v1")::contains).forEach(msg->{
            String name=msg.senderModId();
            try {
                if ("lab.capabilities.v1".equals(msg.method())) {
                    descriptions.put(name,((JsonObject)msg.messageSupplier().get()).deepCopy());
                    return;
                }
                var provider=(Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>>)
                    msg.messageSupplier().get();
                var target="lab.client.v1".equals(msg.method())?clientPlugins:plugins;
                target.put(name,provider.apply((e,data)->{
                    var current=lab;
                    if (current==null || data==null) return;
                    if (e!=null && current.level==e.level() && current.level.getServer().isSameThread())
                        current.trace.custom(e,data);
                    else if (e==null || e.level().isClientSide) view.observe(name,e,data);
                }));
            } catch(Exception ex) {
                LOG.warn("Cannot register optional plugin {}",name,ex);
            }
        });
    }
    void observed(String plugin,JsonObject data) {
        var current=lab;
        if (current==null) return;
        var scope=current.trace.scope;
        if (scope!=null && !pending.offer(new Observation(scope,plugin,data))) lost.incrementAndGet();
    }
    void collect() {
        for (int i=0;i<8192;i++) {
            var entry=pending.poll();
            if (entry==null) break;
            if (entry.trace.equals(lab.trace.scope)) {
                entry.data.addProperty("plugin",entry.plugin);
                lab.trace.record(str(entry.data,"event"),lab.observer,entry.data);
            }
        }
        int dropped=lost.getAndSet(0);
        if (dropped>0) lab.trace.record("client.dropped",lab.observer,obj("count",dropped));
    }
    JsonObject capabilities() {
        var result=new JsonObject();
        var names=new TreeSet<>(plugins.keySet());
        names.addAll(clientPlugins.keySet());
        names.addAll(List.of("entitystudio","vfxstudio"));
        for (String name:names) {
            var desc=descriptions.getOrDefault(name,obj("version",1,"actions",List.of(),"spaces",List.of())).deepCopy();
            desc.addProperty("installed",plugins.containsKey(name)||clientPlugins.containsKey(name));
            desc.addProperty("server",plugins.containsKey(name));
            desc.addProperty("client",clientPlugins.containsKey(name));
            result.add(name,desc);
        }
        result.add("photo",obj("installed",true,"version",1,"spaces",List.of("arena","world"),
                "actions",List.of("frame","waitFor","sync","captureEvents","terrain"),"limits",obj("clients",1,"timeoutFrames",600,"captureLimit",180)));
        result.add("profile_frames",obj("installed",true,"version",1,"clock","wall","maxSubjects",128,"modelTiming",true,"maxCamera",160));
        result.add("grid",GridSampler.capabilities());
        result.add("dimension",obj("installed",true,"version",1,"actions",List.of("list","enter","teleport"),"spaces",List.of("arena","world")));
        result.add("input",obj("installed",true,"version",1,"actions",List.of("aim","press","release","hold","click","clear","crosshair","keys"),"clock","client tick"));
        result.add("observe",obj("installed",true,"version",1,"actions",List.of("snapshot","reset","events","stop"),
                       "audio",opt(config,"audio","muted"),"capacity",2048));
        result.add("step",obj("installed",true,"version",1,"actions",List.of("frozen","continuous","until","inputs"),
                "limits",obj("maxTicks",36000,"transport","integrated")));
        result.add("layout",LayoutArea.capabilities(config));
        result.add("arena",obj("installed",true,"version",1,"spaces",List.of("arena","structure","world"),
                "actions",List.of("paste","capture","restore"),"limits",obj("min",List.of(-22,-3,-22),
                "max",List.of(22,16,22),"maxBytesExclusive",2097152,"snapshot","plain_blocks","entities",false)));
        return result;
    }

    private void restore(ServerStartedEvent event) {
        // A reloaded mob must not spend its attack while the title/loading screen is visible.
        var s=event.getServer();
        if (flag(config,"reopen",false) && !s.isDedicatedServer() && !s.isPublished() &&
                world.equals(s.getWorldData().getLevelName())) s.tickRateManager().setFrozen(true);
    }
    void watch(JsonObject row) {
        if (stepping!=null && matched==null && stopOn.contains(str(row,"event"))) matched=row;
    }
    private void beforeTick(ServerTickEvent.Pre event) {
        if (lab!=null && !stopping && lab.level.getServer()==event.getServer()) {
            var manager=event.getServer().tickRateManager();
            if (!manager.isFrozen() || manager.isSteppingForward()) {
                view.bench.serverStart();
                if(stepping!=null && !inputs.isEmpty()){
                    int offset=(int)(stepSize+lab.level.getGameTime()-untilTick);
                    var input=inputs.remove(offset);
                    if(input!=null){
                        lab.trace.record("input.scheduled",lab.observer,obj("offset",offset,"request",input));
                        try{view.instrument.request(null,"input",input,lab,System.currentTimeMillis()+65000);}
                        catch(Exception ex){lab.trace.record("input.failed",lab.observer,obj("reason",ex.toString()));}
                    }
                }
                lab.beforeStep();
            }
        }
    }

    private void serverTick(ServerTickEvent.Post event) {
        var server=event.getServer();
        if (stopping || !view.entered || server!=view.host || server.isPublished() ||
            !world.equals(server.getWorldData().getLevelName())) return;
        ServerPlayer host=server.getPlayerList().getPlayer(view.player);
        view.bench.serverEnd();
        if (host==null) return;
        ticks.addLast(System.nanoTime());
        if(ticks.size()>41) ticks.removeFirst();
        var level=host.serverLevel();
        try {
            if (lab==null) {
                if (++readyAge<12) return;
                lab=new Lab(this,level,host);
                lab.init(flag(config,"reopen",false));
                write(io.resolve("ready.json"),lab.status());
                LOG.info("GameBridge ready for {}",world);
                return;
            }
            lab.travel.bind(host);
            collect();
            lab.grid.pump();
            if (server.tickRateManager().runsNormally()) lab.afterStep();
            if (stepping!=null) {
                if (matched==null && level.getGameTime()<untilTick) return;
                String key=stepping;
                stepping=null;
                if (continuous) server.tickRateManager().setFrozen(true);
                if (matched!=null) server.tickRateManager().stopStepping();
                if (level.getGameTime()>untilTick) fail(key,"Step overshot requested simulation time");
                else {
                    var result=obj("ticks",stepSize+level.getGameTime()-untilTick,"tick",lab.time(),"gameTime",level.getGameTime());
                    result.addProperty("mode",continuous?"continuous":"frozen");
                    result.addProperty("frozen",server.tickRateManager().isFrozen());
                    if (matched!=null) result.add("match",matched);
                    reply(key,result);
                }
                stopOn.clear();
                inputs.clear();
                matched=null;
                return;
            }
            try (var files=Files.newDirectoryStream(io,"*.req")) {
                for (Path file:files) {
                    String name=file.getFileName().toString();
                    if (!name.matches("[a-f0-9]{32}\\.req")) continue;
                    handle(file,name.substring(0,32));
                    break;
                }
            }
        } catch(Exception ex) {
            LOG.error("GameBridge tick error",ex);
        }
    }
    private void handle(Path file,String key) {
        try {
            check(Files.size(file)<1_048_576,"Request exceeds 1 MiB");
            var q=JsonParser.parseString(Files.readString(file)).getAsJsonObject();
            Files.delete(file);
            check(key.equals(str(q,"id")),"Wrong request ID");
            check(q.get("expires").getAsLong()>=System.currentTimeMillis(),"Request expired");
            String op=str(q,"op");
            var a=q.getAsJsonObject("args");
            if (op.equals("step")) {
                var n=integer(a,"ticks",1,36000,1);
                stopOn.clear();
                if (a.has("until")) {
                    check(lab.trace.active(),"Start a trace before event stepping");
                    for (var v:a.getAsJsonArray("until")) stopOn.add(v.getAsString());
                    check(!stopOn.isEmpty(),"until requires a list of events");
                }
                var manager=lab.level.getServer().tickRateManager();
                check(manager.isFrozen() && !manager.isSteppingForward(),"Freeze the world before stepping");
                continuous=flag(a,"continuous",false);
                inputs.clear();
                if(a.has("inputs")){
                    check(continuous && lab.trace.active(),"Scheduled input requires continuous stepping and an active trace");
                    for (var entry:a.getAsJsonArray("inputs")){
                        var qin=entry.getAsJsonObject().deepCopy();
                        int offset=integer(qin,"at",0,n-1,-1);
                        check(offset>=0 && !inputs.containsKey(offset),"Missing or duplicate input offset");
                        qin.remove("at");str(qin,"action");
                        inputs.put(offset,qin);
                    }
                }
                if (continuous) manager.setFrozen(false);
                else check(manager.stepGameIfPaused(n),"Step failed");
                stepping=key;stepSize=n;untilTick=lab.level.getGameTime()+n;
            } else if (op.equals("stop")) {
                lab.shutdown();
                stopping=true;
                reply(key,obj("closing",true));
                view.quit();
            } else if(op.equals("dimension") || op.equals("teleport")){
                var result=lab.travel.travel(op,a);
                if (result.has("worldPos")) view.arrive(key,result,q.get("expires").getAsLong());
                else reply(key,result);
            } else if(op.equals("probe")){
                var p=lab.observer;
                var target=a.has("target")?lab.actors.get(str(a,"target")):null;
                var data=obj("tick",lab.time(),"worldPos",vec(p.position()),"dimension",Travel.name(lab.level),
                    "onGround",p.onGround(),"mounted",p.isPassenger(),"alive",p.isAlive(),
                    "vehicle",p.isPassenger()?Lab.type(p.getVehicle()):null,
                    "target",target==null?null:obj("uuid",target.getStringUUID(),"loaded",!target.isRemoved(),
                    "dead",target instanceof net.minecraft.world.entity.LivingEntity l && l.isDeadOrDying() ||
                          target.getRemovalReason()==Entity.RemovalReason.KILLED));
                view.instrument.probe(key,data);
            } else if(op.equals("entity")){
                var result=EntitySurvey.run(lab,a);
                if(flag(a,"client",true)) view.instrument.visual(key,result);
                else reply(key,result);
            } else if(op.equals("input") || op.equals("observe") || op.equals("settings")) {
                view.instrument.request(key,op,a,lab,q.get("expires").getAsLong());
            } else if (op.equals("profile_frames")) {
                view.bench.request(key,a,lab,q.get("expires").getAsLong());
            } else if (op.equals("photo") || op.equals("camera")) {
                view.request(key,op,a,lab,q.get("expires").getAsLong());
            } else if (op.equals("plugin") && flag(a,"client",false)) {
                view.plugin(key,a,lab);
            } else reply(key,lab.command(op,a));
        } catch(Exception ex) {
            try { Files.deleteIfExists(file); } catch(Exception ignored) {}
            fail(key,ex.toString());
        }
    }
    void reply(String key,JsonObject result) {
        if(key==null) return;
        var data=obj("id",key,"ok",true,"result",result);
        if (lab!=null && lab.level.getServer().isSameThread()) data.add("context",lab.context());
        submit(key,data);
    }
    void fail(String key,String message) {
        if(key==null){
            observed("gamebridge",obj("event","client.input_failed","reason",message,"frame",view.frameNumber()));
            return;
        }
        submit(key,obj("id",key,"ok",false,"error",message));
    }
    private void submit(String key,JsonObject data) {
        try {write(io.resolve(key+".reply"),data);}
        catch(Exception ex) {LOG.error("Cannot save reply",ex);}
    }
}
