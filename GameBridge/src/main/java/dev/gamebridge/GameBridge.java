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
    final Map<String,BiFunction<Entity,JsonObject,JsonObject>> propTimelines=new ConcurrentHashMap<>();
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
    private SimulationStep step;
    private JsonObject lastStep;
    private long nextPoll;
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
        NeoForge.EVENT_BUS.addListener(net.neoforged.bus.api.EventPriority.LOWEST,this::serverTick);
        NeoForge.EVENT_BUS.addListener((net.neoforged.neoforge.event.server.ServerStoppingEvent event)->{
            if(lab!=null && event.getServer()==lab.level.getServer() && step!=null)
                finish("interrupted","Server stopping");
        });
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
        InterModComms.getMessages("gamebridge", Set.of("lab.v1","lab.client.v1","lab.capabilities.v1","lab.prop.v1")::contains).forEach(msg->{
            String name=msg.senderModId();
            try {
                // A host may already provide its own lab.v1 adapter for gameplay commands.
                if ("lab.prop.v1".equals(msg.method())) {
                    propTimelines.put(name,(BiFunction<Entity,JsonObject,JsonObject>)msg.messageSupplier().get());
                    return;
                }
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
                lab.trace.recordClient(str(entry.data,"event"),lab.observer,entry.data);
            }
        }
        int dropped=lost.getAndSet(0);
        if (dropped>0) lab.trace.record("client.dropped",lab.observer,obj("count",dropped));
    }
    JsonObject capabilities() {
        var result=new JsonObject();
        var names=new TreeSet<>(plugins.keySet());
        names.addAll(propTimelines.keySet());
        names.addAll(clientPlugins.keySet());
        names.addAll(List.of("entitystudio","vfxstudio"));
        for (String name:names) {
            var desc=descriptions.getOrDefault(name,obj("version",1,"actions",List.of(),"spaces",List.of())).deepCopy();
            desc.addProperty("installed",plugins.containsKey(name)||clientPlugins.containsKey(name)||propTimelines.containsKey(name));
            desc.addProperty("server",plugins.containsKey(name));
            desc.addProperty("client",clientPlugins.containsKey(name));
            if (propTimelines.containsKey(name)) desc.addProperty("propTimeline",1);
            result.add(name,desc);
        }
        result.add("photo",obj("installed",true,"version",1,"spaces",List.of("arena","world"),
                "actions",List.of("frame","waitFor","sync","captureEvents","terrain"),"limits",obj("clients",1,"timeoutFrames",600,"captureLimit",180)));
        result.add("take_probe",obj("installed",true,"version",1,"actions",List.of("arm","stop","status","toggle"),
                "matrices","camera_relative","fixture","minecraft:sheep","preset","benchmark"));
        result.add("profile_frames",obj("installed",true,"version",1,"clock","wall","maxSubjects",128,"modelTiming",true,
                "maxCamera",160,"scene",true,"sceneFenced",true));
        result.add("grid",GridSampler.capabilities());
        result.add("dimension",obj("installed",true,"version",1,"actions",List.of("list","enter","teleport"),"spaces",List.of("arena","world")));
        result.add("input",obj("installed",true,"version",1,"actions",List.of("aim","press","release","hold","click","clear","crosshair","keys"),"clock","client tick"));
        result.add("observe",obj("installed",true,"version",1,"actions",List.of("snapshot","reset","events","stop"),
                       "audio",opt(config,"audio","muted"),"capacity",2048));
        result.add("step",obj("installed",true,"version",2,"actions",List.of("frozen","continuous","until","inputs","speed"),
                "limits",obj("maxTicks",36000,"maxSpeedTicks",SimulationStep.MAX_TICKS,"transport","integrated")));
        result.add("speed",obj("installed",true,"version",1,"scope","server","actions",List.of("status","cancel"),
                "modes",List.of("normal","rate","sprint","slow"),"background",true,"clientSynchronized",false));
        result.add("layout",LayoutArea.capabilities(config));
        result.add("motion",obj("installed",true,"version",1,"jumpCount","local ground jumps since session start",
            "fields",List.of("autoJump","jumpCount","horizontalCollision","headCollision")));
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
    boolean watches(Entity e){return step!=null && step.watches(e);}
    void watch(JsonObject row,Entity e,boolean client) {
        if(step!=null && (!client || !step.managed)) step.observe(row,e);
    }
    private void beforeTick(ServerTickEvent.Pre event) {
        if(lab==null || stopping || lab.level.getServer()!=event.getServer()) return;
        var manager=event.getServer().tickRateManager();
        try {
            // Late Post listeners can publish an event after our own boundary check.
            if(step!=null && step.matched()) finish("event",null);
            // A long sleep at low TPS may have consumed the remaining wall budget.
            else if(step!=null && step.expired()) finish("timeout",null);
            if(!manager.isFrozen() || manager.isSteppingForward()){
                view.bench.serverStart();
                if(step!=null) step.before();
                lab.beforeStep();
            }
        } catch(Exception ex){
            if(step!=null) finish("error",ex.toString());
            LOG.error("GameBridge pre-tick error",ex);
        }
    }

    private JsonObject finish(String reason,String failure){
        var task=step;
        step=null;
        var result=task.finish(reason,failure);
        if(task.managed){
            lastStep=result;
            String name="speed_"+task.id+".json";
            result.addProperty("report",name);
            try {write(io.resolve(name),result);}
            catch(Exception e){
                result.addProperty("reportError",e.toString());
                result.remove("report");
            }
        }
        if(!task.background) reply(task.id,result);
        return result;
    }

    private void beginStep(String key,JsonObject args) throws Exception {
        step=new SimulationStep(lab,key,args);
        nextPoll=0;
        try{
            step.start();
            if(step.matched()){
                boolean detached=step.background;
                var report=finish("condition",null);
                if(detached) reply(key,report);
            } else if(step.background) reply(key,step.status());
        }catch(Exception e){
            if(step==null) throw e;
            boolean detached=step.background;
            var report=finish("error",e.toString());
            if(detached) reply(key,report);
        }
    }

    private JsonObject speed(JsonObject args) throws Exception {
        String action=opt(args,"action","status");
        String wanted=opt(args,"jobId","");
        check(wanted.isEmpty() || wanted.matches("[a-f0-9]{32}"),"Invalid step job ID");
        if(action.equals("cancel")){
            if(step==null) return obj("cancelled",false,"state","idle");
            check(wanted.isEmpty() || wanted.equals(step.id),"Different step running. Check speed status.");
            return obj("cancelled",true,"result",finish("cancelled",null));
        }
        check(action.equals("status"),"Expected speed status or cancel");
        if(step!=null && (wanted.isEmpty() || wanted.equals(step.id))) return step.status();
        if(!wanted.isEmpty()){
            if(lastStep!=null && str(lastStep,"jobId").equals(wanted)) return lastStep;
            var report=io.resolve("speed_"+wanted+".json");
            check(Files.isRegularFile(report,LinkOption.NOFOLLOW_LINKS),"Unknown step in this session");
            return JsonParser.parseString(Files.readString(report)).getAsJsonObject();
        }
        var manager=lab.level.getServer().tickRateManager();
        return obj("state","idle","frozen",manager.isFrozen(),"simulationRate",manager.tickrate(),
                "sprinting",manager.isSprinting(),"last",lastStep);
    }

    private void serverTick(ServerTickEvent.Post event) {
        var server=event.getServer();
        if(stopping || (server!=view.host && (lab==null || server!=lab.level.getServer()))) return;
        try {
            if(!view.entered || server!=view.host || server.isPublished() ||
                    !world.equals(server.getWorldData().getLevelName())){
                if(step!=null) finish("interrupted","Isolated world is no longer active");
                return;
            }
            ServerPlayer host=server.getPlayerList().getPlayer(view.player);
            view.bench.serverEnd();
            if(host==null){
                if(step!=null) finish("interrupted","Observer disconnected");
                return;
            }
            ticks.addLast(System.nanoTime());
            if(ticks.size()>41) ticks.removeFirst();
            if(lab==null){
                if(++readyAge<12) return;
                lab=new Lab(this,host.serverLevel(),host);
                lab.init(flag(config,"reopen",false));
                write(io.resolve("ready.json"),lab.status());
                LOG.info("GameBridge ready for {}",world);
                return;
            }
            boolean simulated=server.tickRateManager().runsNormally();
            if(step!=null && simulated) step.countTick();
            lab.travel.bind(host);
            collect();
            lab.grid.pump();
            if(simulated) lab.afterStep();
            if(step!=null){
                String reason;
                try { reason=step.boundary(); }
                catch(IllegalArgumentException ex){
                    // The watched actor or chunk can disappear during simulation.
                    finish("error",ex.toString());
                    return;
                }
                if(reason!=null){finish(reason,null);return;}
                // Keep cancellation responsive without doing filesystem I/O at sprint TPS.
                if(System.nanoTime()<nextPoll) return;
                nextPoll=System.nanoTime()+15_000_000L;
            }
            try(var files=Files.newDirectoryStream(io,"*.req")){
                for(Path file:files){
                    String name=file.getFileName().toString();
                    if(!name.matches("[a-f0-9]{32}\\.req")) continue;
                    handle(file,name.substring(0,32));
                    break;
                }
            }
        } catch(Exception ex) {
            if(step!=null) finish("error",ex.toString());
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
            if(step!=null && (op.equals("freeze") || op.equals("stop"))) finish("cancelled",null);
            check(step==null || op.equals("speed") || op.equals("status"),
                    "Step in progress. Use speed status or speed cancel.");
            if(op.equals("step")){
                beginStep(key,a);
            } else if(op.equals("speed")){
                reply(key,speed(a));
            } else if(op.equals("status") && step!=null){
                var status=lab.status();
                status.add("activeStep",step.status());
                reply(key,status);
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
