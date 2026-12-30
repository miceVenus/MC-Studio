package dev.gamebridge;

import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import net.minecraft.client.*;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.client.renderer.*;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.Difficulty;
import net.minecraft.world.entity.*;
import net.minecraft.world.level.*;
import net.minecraft.world.level.levelgen.WorldOptions;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.phys.*;
import net.neoforged.neoforge.client.event.*;
import net.neoforged.neoforge.common.NeoForge;
import static dev.gamebridge.Jsons.*;

final class ClientView {
    private final GameBridge bridge;
    final Instruments instrument;
    final FrameBench bench;
    final TakeLens lens;
    boolean recordingFrame(){
        return drawing && (!captures.isEmpty() || (bridge.lab!=null && !bridge.lab.trace.captureEvents.isEmpty()));
    }
    private record Arrival(String key, JsonObject receipt, long expires, long first) {}
    private final Queue<Arrival> arrivals=new ArrayDeque<>();
    private final Set<Object> handled=Collections.newSetFromMap(new IdentityHashMap<>());
    private final JsonArray decisions=new JsonArray();
    private boolean opening;
    private String lastScreen;
    private int startupTicks;
    volatile boolean entered;
    IntegratedServer host;
    UUID player;
    volatile int fps;
    private Entity eye;
    private int follow=-1;
    private Vec3 followOffset;
    private boolean boxes;
    private boolean rays,paths;
    private List<Segment> segments=List.of();
    private record Segment(Vec3 from,Vec3 to,boolean navigation,boolean blocked) {}
    private Vec3 aim;
    private float yaw, pitch;
    private Vec3 position=ORIGIN.add(7,4,8);
    private final Queue<Capture> captures=new ArrayDeque<>();
    private volatile long frames;
    private double worldFov;
    private long worldFovFrame=-1;
    private boolean drawing;
    private float fraction;
    private String autoScope;
    private int autoCount;
    private final JsonArray observedThisFrame=new JsonArray();
    private final Deque<JsonObject> evidence=new ArrayDeque<>();
    long frameNumber(){return frames;}

    private record Capture(String key, String name, long frame, long last, boolean exact, long expires,
                           JsonObject context, Map<String,Integer> subjects, JsonObject sync,JsonObject waitFor,TerrainGate terrain) {}

    /** Receiving the landing chunk does not imply its neighbors have any visible meshes yet. */
    private static final class TerrainGate {
        final int radius,minimum,hold;
        int stable,last=-1;
        final ReviewFrame review;
        TerrainGate(JsonObject args,Lab lab) throws Exception {
            review=args.has("review")?new ReviewFrame(lab,args.getAsJsonObject("review")):null;
            radius=integer(args,"radius",0,4,2);
            minimum=integer(args,"minSections",0,4096,1);
            hold=integer(args,"stableFrames",1,120,8);
        }
        boolean ready(Minecraft mc,JsonObject result){
            var pos=new ChunkPos(BlockPos.containing(mc.gameRenderer.getMainCamera().getPosition()));
            int loaded=0,required=(2*radius+1)*(2*radius+1);
            for(int x=pos.x-radius;x<=pos.x+radius;x++)
                for(int z=pos.z-radius;z<=pos.z+radius;z++)
                    if(mc.level.getChunkSource().hasChunk(x,z))loaded++;
            var r=mc.levelRenderer;
            int sections=r.countRenderedSections();
            boolean idle=r.hasRenderedAllSections();
            var report=obj("radius",radius,"loaded",loaded,"needed",required,"renderedSections",sections,"idle",idle);
            boolean updated=review==null || review.ready(mc,report,result.get("frame").getAsLong());
            if(updated && loaded==required && sections>=minimum && sections==last && idle) stable++;
            else stable=0;
            last=sections;
            report.addProperty("stableFrames",stable);
            result.add("terrain",report);
            return stable>=hold;
        }
    }

    void observe(String plugin,Entity subject,JsonObject input) {
        var mc=Minecraft.getInstance();
        if (!mc.isSameThread() || mc.player==null || mc.level==null || bridge.lab==null) return;
        var row=input.deepCopy();
        if (!row.has("event") || !row.get("event").isJsonPrimitive() || !row.getAsJsonPrimitive("event").isString() ||
                !row.get("event").getAsString().matches("[a-zA-Z0-9_.-]{1,80}")) return;
        if (!str(row,"event").startsWith("vfx.") && !str(row,"event").startsWith("client."))
            row.addProperty("event","client."+plugin+"."+str(row,"event"));
        row.addProperty("plugin",plugin);
        row.addProperty("clientDimension",mc.level.dimension().location().toString());
        row.addProperty("origin","client");
        row.addProperty("observer",mc.player.getStringUUID());
        row.addProperty("bridgeFrame",frames+(drawing?1:0));
        if (!row.has("renderFrame")) row.addProperty("renderFrame",frames+(drawing?1:0));
        if (subject!=null && !row.has("entityUUID")) row.addProperty("entityUUID",subject.getStringUUID());
        row.addProperty("clientNs",Long.toString(System.nanoTime()));
        row.addProperty("clientTime",mc.level.getGameTime());
        row.addProperty("traceId",bridge.lab.trace.scope);
        if (drawing && str(row,"event").equals("vfx.rendered") && subject!=null) {
            var id=net.minecraft.core.registries.BuiltInRegistries.ENTITY_TYPE.getKey(subject.getType());
            var fn=bridge.plugins.get(id.getNamespace());
            if (fn!=null) {
                try {
                    var visual=fn.apply(subject,obj("action","visual"));
                    if (visual!=null) {
                        row.add("drawSubject",obj("uuid",subject.getStringUUID(),"type",id.toString(),
                            "feet",vec(subject.getPosition(fraction)),"fraction",fraction,"visual",visual,"bridgeFrame",frames+1));
                    }
                } catch(RuntimeException ignored) {
                    row.addProperty("drawSubjectUnavailable",true);
                }
            }
        }
        var trace=bridge.lab.trace;
        if (drawing && trace.scope!=null && trace.captureEvents.contains(str(row,"event"))) {
            if (!trace.scope.equals(autoScope)) {
                autoScope=trace.scope;
                autoCount=0;
                clearFrameEvents();
            }
            observedThisFrame.add(obj("event",row.get("event"),"plugin",plugin,"seq",row.get("seq"),
                    "entityUUID",row.get("entityUUID"),"cast",row.get("cast"),"clip",row.get("clip"),
                    "cueId",row.get("cueId"),"instanceId",row.get("instanceId"),"skillTick",row.get("skillTick")));
        }
        evidence.addLast(row);
        if (evidence.size()>2048) evidence.removeFirst();
        bridge.observed(plugin,row.deepCopy());
    }
    void plugin(String key,JsonObject input,Lab lab) {
        var plugin=label(input,"plugin");
        var fn=bridge.clientPlugins.get(plugin);
        check(fn!=null,"Missing client plugin "+plugin+" in "+str(bridge.config,"profile")+
                ". Installed: "+bridge.clientPlugins.keySet()+". Check status.capabilities.");
        int id=input.has("id")?lab.find(str(input,"id")).getId():-1;
        var context=lab.context();
        var args=input.deepCopy();
        String observer=lab.observer.getStringUUID();
        check(!input.has("observer") || observer.equals(str(input,"observer")) || "observer".equals(str(input,"observer")),
              "Requested observer unavailable");
        args.addProperty("observer",observer);
        if (args.has("pos")) args.add("worldPos",GSON.toJsonTree(vec(pos(input,"pos"))));
        if ("preview".equals(str(input,"action"))) args.addProperty("source","preview");
        var mc=Minecraft.getInstance();
        mc.execute(()->{
            try {
                check(mc.level!=null && mc.player!=null,"No active client");
                var subject=id<0?mc.player:mc.level.getEntity(id);
                check(subject!=null,"Client entity unavailable");
                args.addProperty("bridgeFrame",frames);
                var result=fn.apply(subject,args).deepCopy();
                result.add("context",context);
                result.addProperty("observer",observer);
                result.addProperty("bridgeFrame",frames);
                bridge.reply(key,result);
            } catch(Exception e){bridge.fail(key,e.toString());}
        });
    }

    ClientView(GameBridge bridge) {
        this.bridge=bridge;
        bench=new FrameBench(bridge,this);
        instrument=new Instruments(this,bridge);
        lens=new TakeLens(bridge,this);
        var bus=NeoForge.EVENT_BUS;
        bus.addListener(this::tick);
        bus.addListener(this::frame);
        bus.addListener(this::debug);
        bus.addListener(this::prepare);
        // Hand and scene projections have different FOVs. Match only the world projection.
        bus.addListener(net.neoforged.bus.api.EventPriority.LOWEST,(ViewportEvent.ComputeFov event)->{
            if(event.usedConfiguredFov()){
                worldFov=event.getFOV();
                worldFovFrame=frames+1;
            }
        });
    }
    private void tick(ClientTickEvent.Post event) {
        Minecraft mc=Minecraft.getInstance();
        if (!entered && ++startupTicks%10==0) {
            if (Files.exists(bridge.io.resolve("stop.startup"))) {mc.stop();return;}
            String screen=mc.screen==null?"game":mc.screen.getClass().getName();
            String stage=screen+(mc.getOverlay()==null?"":" + loading");
            if (!stage.equals(lastScreen)) {
                lastScreen=stage;
                GameBridge.LOG.info("GameBridge screen {}",stage);
                try {write(bridge.io.resolve("startup.json"),obj("stage",stage,"opening",opening,"history",decisions));}
                catch(java.io.IOException ex) {GameBridge.LOG.warn("Unable to write startup status",ex);}
            }
        }
        if (!entered && opening && mc.screen!=null && mc.getOverlay()==null) startup(mc);
        if (!opening && mc.screen instanceof TitleScreen && mc.getOverlay()==null) {
            opening=true;
            mc.options.pauseOnLostFocus=false;
            var world=bridge.world;
            if (flag(bridge.config,"reopen",false)) {
                mc.createWorldOpenFlows().openWorld(world,mc::stop);
            } else {
                var cfg=WorldSetup.config(bridge);
                var options=new WorldOptions(bridge.config.get("seed").getAsLong(),flag(cfg,"generateStructures",false),flag(cfg,"bonusChest",false));
                LevelSettings level;
                try {level=WorldSetup.level(world,cfg);}
                catch(IllegalArgumentException ex){
                    try {write(bridge.io.resolve("startup-failure.json"),obj("stage","worldSettings","reason",ex.getMessage()));}
                    catch(Exception e){GameBridge.LOG.error("world settings",e);}
                    return;
                }
                mc.createWorldOpenFlows().createFreshLevel(world,level,options,WorldPresets::createNormalWorldDimensions,mc.screen);
            }
        }
        if (mc.level==null || mc.player==null || mc.getSingleplayerServer()==null) return;
        if (!entered && mc.screen==null && mc.getOverlay()==null) {
            host=mc.getSingleplayerServer();
            if (!bridge.world.equals(host.getWorldData().getLevelName())) return;
            player=mc.player.getUUID();
            mc.options.hideGui=!"survival".equals(opt(WorldSetup.config(bridge),"preset","laboratory"));
            mc.options.bobView().set(false);
            entered=true;
        }
        fps=mc.getFps();
        instrument.tick(mc);
    }
    private void prepare(RenderFrameEvent.Pre event) {
        bench.pre();
        lens.begin();
        drawing=true;
        Minecraft mc=Minecraft.getInstance();
        fraction=mc.level==null || mc.level.tickRateManager().isFrozen()?0:event.getPartialTick().getGameTimeDeltaPartialTick(false);
        if (eye==null || mc.level==null || mc.getCameraEntity()!=eye) return;
        if (follow>=0) {
            Entity e=mc.level.getEntity(follow);
            if (e!=null) {
                aim=e.getBoundingBox().getCenter();
                if (followOffset!=null) position=aim.add(followOffset);
            }
        }
        if (aim!=null) {
            Vec3 v=aim.subtract(position);
            yaw=(float)Math.toDegrees(Math.atan2(-v.x,v.z));
            pitch=(float)-Math.toDegrees(Math.atan2(v.y,v.horizontalDistance()));
        }
        eye.moveTo(position,yaw,pitch);
    }
    Runnable benchCamera(JsonObject args){
        var mc=Minecraft.getInstance();
        var original=mc.getCameraEntity();
        var type=mc.options.getCameraType();
        var oldEye=eye;var oldFollow=follow;var offset=followOffset;
        var oldAim=aim;var oldPosition=position;var oldYaw=yaw;var oldPitch=pitch;
        var hud=mc.options.hideGui;var oldBoxes=boxes;var oldPaths=paths;var oldRays=rays;
        Runnable restore=()->{
            eye=oldEye;follow=oldFollow;followOffset=offset;aim=oldAim;position=oldPosition;
            yaw=oldYaw;pitch=oldPitch;
            mc.options.hideGui=hud;boxes=oldBoxes;paths=oldPaths;rays=oldRays;
            mc.options.setCameraType(type);
            if(mc.level!=null)mc.setCameraEntity(original!=null && original.level()==mc.level?original:mc.player);
        };
        try {
            var point=ORIGIN.add(xyz(args,"pos",160));
            setCamera(obj("look",args.get("look")),-1);
            position=point;
        }
        catch(RuntimeException error){restore.run();throw error;}
        return restore;
    }
    private void setCamera(JsonObject args,int tracked) {
        Minecraft mc=Minecraft.getInstance();
        String mode=opt(args,"mode","free");
        if (mode.equals("first") || mode.equals("third")) {
            var actor=tracked<0?mc.player:mc.level.getEntity(tracked);
            check(actor!=null,"Camera target is not on the client yet. Step once before attaching.");
            eye=null;
            mc.options.setCameraType(mode.equals("first")?CameraType.FIRST_PERSON:CameraType.THIRD_PERSON_BACK);
            mc.setCameraEntity(actor);
        } else {
            check(mode.equals("free"),"mode must be first, third or free");
            follow=tracked;
            followOffset=args.has("offset")?xyz(args,"offset",24):null;
            if (args.has("pos")) position=pos(args,"pos");
            if (args.has("worldPos")) {
                var world=xyz(args,"worldPos",30000000);
                check(world.distanceToSqr(mc.player.position())<=32*32,"Move observer near the free camera first");
                position=world;
            }
            aim=args.has("look")?pos(args,"look"):null;
            yaw=(float)num(args,"yaw",-360,360,0);
            pitch=(float)num(args,"pitch",-90,90,0);
            if (eye==null) eye=EntityType.MARKER.create(mc.level);
            check(eye!=null,"Camera entity unavailable");
            mc.options.setCameraType(CameraType.FIRST_PERSON);
            mc.setCameraEntity(eye);
        }
        if (args.has("fov")) mc.options.fov().set(integer(args,"fov",30,110,62));
        mc.options.hideGui=!flag(args,"hud",false);
        boxes=flag(args,"boxes",false);
        paths=flag(args,"paths",false);
        rays=flag(args,"rays",false);
    }

    private static List<Segment> diagnosticLines(Lab lab) {
        // Freeze the debug geometry on the server thread. Never read the server's path from rendering code.
        var result=new ArrayList<Segment>();
        for (var from:lab.actors.values()) {
            if (!(from instanceof Mob mob) || !from.isAlive()) continue;
            var path=mob.getNavigation().getPath();
            if (path!=null && !path.isDone()) {
                var last=mob.position().add(0,.12,0);
                for (int i=path.getNextNodeIndex();i<Math.min(path.getNodeCount(),path.getNextNodeIndex()+48);i++) {
                    var next=path.getEntityPosAtNode(mob,i).add(0,.12,0);
                    result.add(new Segment(last,next,true,false));
                    last=next;
                }
            }
            for (var to:lab.actors.values()) {
                if (!(to instanceof ServerPlayer) || !to.isAlive()) continue;
                var a=from.getEyePosition();var b=to.getBoundingBox().getCenter();
                var hit=lab.level.clip(new ClipContext(a,b,ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,from));
                boolean blocked=hit.getType()==HitResult.Type.BLOCK;
                result.add(new Segment(a,blocked?hit.getLocation():b,false,blocked));
            }
        }
        return result;
    }
    void request(String key,String op,JsonObject a,Lab lab,long expires) throws Exception {
        String name=op.equals("photo")?label(a,"name"):null;
        int wait=integer(a,"frames",1,180,op.equals("photo")?5:4);
        int tracked=a.has("follow")?lab.find(str(a,"follow")).getId():-1;
        var context=lab.context();
        boolean exact=a.has("frame");
        check(!exact || !a.has("frames"),"Specify either frame or frames");
        long absolute=integer(a,"frame",1,Integer.MAX_VALUE,1);
        int timeout=integer(a,"timeoutFrames",1,600,180);
        var sync=a.has("sync")?a.getAsJsonObject("sync"):new JsonObject();
        var gate=a.has("terrain")?new TerrainGate(a.getAsJsonObject("terrain"),lab):null;
        check(gate==null || !exact,"Terrain settling and exact frame are mutually exclusive");
        var predicate=a.has("waitFor")?a.getAsJsonObject("waitFor"):new JsonObject();
        if (a.has("waitFor")) check(lab.trace.active() && predicate.has("event"),"waitFor needs an active trace and event");
        if (a.has("observer"))
            check(str(a,"observer").equals("observer") || lab.observer.getStringUUID().equals(str(a,"observer")),
                    "Observer not connected");
        var snapshot=diagnosticLines(lab);
        Map<String,Integer> subjects=new LinkedHashMap<>();
        lab.actors.forEach((id,e)->subjects.put(id,e.getId()));
        Minecraft.getInstance().execute(()->{
            try {
                if (name==null) setCamera(a,tracked);
                segments=snapshot;
                check(!exact || absolute>frames,"Requested render frame already passed");
                long first=exact?absolute:frames+wait;
                check(first<=frames+timeout,"Requested frame exceeds timeoutFrames");
                for (String id:sync.keySet()) check(subjects.containsKey(id),"Unknown sync actor "+id);
                captures.add(new Capture(key,name,first,exact?first:frames+timeout,exact,expires,context,subjects,sync,predicate,gate));
            } catch(Exception e) {bridge.fail(key,e.toString());}
        });
    }

    private void clearFrameEvents() {
        while (!observedThisFrame.isEmpty()) observedThisFrame.remove(observedThisFrame.size()-1);
    }
    private void captureObservedFrame() {
        if (observedThisFrame.isEmpty()) return;
        try {
            if (bridge.lab==null || !autoScope.equals(bridge.lab.trace.scope)) return;
            var mc=Minecraft.getInstance();
            check(mc.level!=null && mc.screen==null && mc.getOverlay()==null,"World frame not ready");
            check(++autoCount<=bridge.lab.trace.captureLimit,"Per-trace screenshot limit reached");
            var camera=mc.gameRenderer.getMainCamera();
            String file="auto_"+autoScope+"_"+frames+".png";
            var result=obj("event","client.frame","origin","client","bridgeFrame",frames,
                    "observer",mc.player.getStringUUID(),"clientTime",mc.level.getGameTime(),
                    "camera",obj("space","world","position",vec(camera.getPosition()),"yaw",camera.getYRot(),
                                 "pitch",camera.getXRot(),"fov",mc.options.fov().get()),
                    "matches",observedThisFrame.deepCopy(),"file",file,"clientNs",Long.toString(System.nanoTime()));
            lens.attach(result,frames);
            long captureStart=System.nanoTime();
            try (var pixels=Screenshot.takeScreenshot(mc.getMainRenderTarget())) {
                pixels.writeToFile(bridge.io.resolve("shots").resolve(file));
                result.addProperty("width",pixels.getWidth());
                result.addProperty("height",pixels.getHeight());
            }
            result.addProperty("captureMs",(System.nanoTime()-captureStart)/1e6);
            if (autoScope.equals(bridge.lab.trace.scope)) bridge.observed("gamebridge",result);
        } catch(Exception ex) {
            bridge.observed("gamebridge",obj("event","client.capture_failed","bridgeFrame",frames,
                    "matches",observedThisFrame.deepCopy(),"reason",ex.toString()));
        } finally {clearFrameEvents();}
    }
    private void frame(RenderFrameEvent.Post event) {
        bench.post();
        frames++;
        drawing=false;
        captureObservedFrame();
        if(!arrivals.isEmpty()){
            var mc=Minecraft.getInstance();
            var job=arrivals.peek();
            if (System.currentTimeMillis()>=job.expires-200) {
                arrivals.remove();bridge.fail(job.key,"Teleport submitted but client did not settle. Inspect status.");
            } else if (mc.level!=null && mc.player!=null && mc.screen==null && mc.getOverlay()==null &&
                    frames>job.first+2 && mc.level.dimension().location().toString().equals(str(job.receipt,"dimension")) &&
                    mc.level.hasChunkAt(mc.player.blockPosition()) &&
                    mc.player.position().distanceToSqr(xyz(job.receipt,"worldPos",30000000))<4) {
                arrivals.remove();
                job.receipt.addProperty("clientFrame",frames);
                job.receipt.add("clientPos",GSON.toJsonTree(vec(mc.player.position())));
                bridge.reply(job.key,job.receipt);
            }
        }
        var shot=captures.peek();
        if (shot==null || frames<shot.frame) return;
        var mc=Minecraft.getInstance();
        try {
            check(System.currentTimeMillis()<shot.expires,"Capture request expired");
            check(!shot.exact || frames==shot.frame,"Requested frame missed");
            check(shot.context.get("traceId").equals(GSON.toJsonTree(bridge.lab.trace.scope)),"Trace changed before screenshot");
            check(mc.level!=null && mc.screen==null && mc.getOverlay()==null,"World frame not ready");
            var camera=mc.gameRenderer.getMainCamera();
            var result=obj("tick",shot.context.get("tick"),"frame",frames,"fps",mc.getFps(),"eye",relative(camera.getPosition()),
                    "yaw",camera.getYRot(),"pitch",camera.getXRot(),"fov",mc.options.fov().get(),
                    "worldFov",worldFovFrame==frames?worldFov:null,
                    "clientTime",mc.level.getGameTime(),"boxes",boxes,"renderFrame",frames,
                    "observer",mc.player.getStringUUID(),"worldEye",vec(camera.getPosition()),
                    "cameraMode",mc.getCameraEntity()!=mc.player?"free":mc.options.getCameraType().isFirstPerson()?"first":"third",
                    "pose",lower(mc.player.getPose()),"playerFeet",vec(mc.player.position()),
                    "gameMode",lower(mc.gameMode.getPlayerMode()),"particles",lower(mc.options.particles().get()),
                    "dimension",mc.level.dimension().location().toString(),"dayTime",mc.level.getDayTime(),
                    "rain",mc.level.isRaining(),"thunder",mc.level.isThundering(),
                    "monotonicNs",Long.toString(System.nanoTime()),"context",shot.context);
            lens.attach(result,frames);
            var states=new JsonObject();
            for (var entry:shot.subjects.entrySet()) {
                var e=mc.level.getEntity(entry.getValue());
                if (e!=null) {
                    var visual=obj("pos",relative(e.position()),"box",box(e.getBoundingBox()),"uuid",e.getStringUUID());
                    if(lens.drawn(e.getId())!=null)visual.add("draw",lens.drawn(e.getId()));
                    var fn=bridge.plugins.get(net.minecraft.core.registries.BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).getNamespace());
                    if (fn!=null) visual.add("visual",fn.apply(e,
                        bridge.lab!=null && bridge.lab.take!=null ? obj("action","visual","bridgeFrame",frames) : obj("action","visual")));
                    states.add(entry.getKey(),visual);
                }
            }
            result.add("entities",states);
            boolean ready=shot.terrain==null || shot.terrain.ready(mc,result);
            for (var rule:shot.sync.entrySet()) {
                var state=states.getAsJsonObject(rule.getKey());
                var visual=state==null?null:state.getAsJsonObject("visual");
                if (visual==null || !rule.getValue().equals(visual.get("frame")) ||
                        !rule.getValue().equals(visual.get("renderedFrame"))) ready=false;
            }
            if (!shot.waitFor.isEmpty()) {
                var matched=evidence.stream().filter(row->shot.context.get("traceId").equals(row.get("traceId")) &&
                        shot.waitFor.entrySet().stream().allMatch(pair->pair.getValue().equals(row.get(pair.getKey())))).findFirst();
                if (matched.isEmpty()) ready=false;
                else result.add("matchedObservation",matched.get());
            }
            if (!ready && frames<shot.last) return;
            check(ready,"Timed out waiting for matching client frame, sync="+shot.sync+", waitFor="+shot.waitFor+", terrain="+result.get("terrain"));
            var guides=new JsonArray();
            for (var line:segments) if (line.navigation?paths:rays)
                guides.add(obj("from",relative(line.from),"to",relative(line.to),"blocked",line.blocked,
                        "kind",line.navigation?"path":"sight"));
            result.add("guides",guides);
            if (shot.name!=null) {
                Path file=bridge.io.resolve("shots").resolve(shot.name+".png");
                check(!Files.exists(file),"Frame already exists, use a new name");
                long captureStart=System.nanoTime();
                try (var pixels=Screenshot.takeScreenshot(mc.getMainRenderTarget())) {
                    pixels.writeToFile(file);
                    result.addProperty("width",pixels.getWidth());
                    result.addProperty("height",pixels.getHeight());
                }
                result.addProperty("file",file.toAbsolutePath().toString());
                result.addProperty("captureMs",(System.nanoTime()-captureStart)/1e6);
            }
            captures.remove();
            bridge.reply(shot.key,result);
        } catch(Exception ex) {captures.remove(shot);bridge.fail(shot.key,ex.toString());}
    }
    private void debug(RenderLevelStageEvent evt) {
        if ((!boxes && !paths && !rays) || evt.getStage()!=RenderLevelStageEvent.Stage.AFTER_PARTICLES) return;
        var mc=Minecraft.getInstance();
        if (mc.level==null) return;
        var source=mc.renderBuffers().bufferSource();
        var lines=source.getBuffer(RenderType.lines());
        var ps=evt.getPoseStack();
        var offset=evt.getCamera().getPosition().scale(-1);
        if (boxes) for (Entity e:mc.level.entitiesForRendering()) {
            if (!e.isSpectator() && e.position().distanceToSqr(ORIGIN)<32*32)
                LevelRenderer.renderLineBox(ps,lines,e.getBoundingBox().move(offset),.18f,.72f,1f,1f);
        }
        for (var line:segments) {
            if (!(line.navigation?paths:rays)) continue;
            var a=line.from.add(offset);var b=line.to.add(offset);
            var n=b.subtract(a).normalize();
            if (n.lengthSqr()<.1) continue;
            int color=line.navigation?0xffc44bff:line.blocked?0xffff3e26:0xff35ef88;
            for (var p:new Vec3[]{a,b}) lines.addVertex(ps.last(),(float)p.x,(float)p.y,(float)p.z)
                    .setColor(color).setNormal(ps.last(),(float)n.x,(float)n.y,(float)n.z);
            if (line.blocked) LevelRenderer.renderLineBox(ps,lines,new AABB(b,b).inflate(.12),1f,.22f,.06f,1f);
        }
        source.endBatch(RenderType.lines());
    }
    void arrive(String key,JsonObject result,long expires){
        Minecraft.getInstance().execute(()->arrivals.add(new Arrival(key,result,expires,frames)));
    }
    void releaseInput(){Minecraft.getInstance().execute(instrument::clear);}
    void rebind(){
        var mc=Minecraft.getInstance();
        mc.execute(()->{
            instrument.clear(); eye=null; follow=-1; aim=null; segments=List.of();
            position=ORIGIN.add(7,4,8);
            if(mc.player!=null) mc.setCameraEntity(mc.player);
            while(!captures.isEmpty()) bridge.fail(captures.remove().key,"Dimension changed before capture");
            evidence.clear(); clearFrameEvents();
        });
    }
    private static String translation(net.minecraft.network.chat.Component component) {
        return component.getContents() instanceof net.minecraft.network.chat.contents.TranslatableContents t?t.getKey():"";
    }
    private void startup(Minecraft mc){
        var screen=mc.screen;
        if (handled.contains(screen) || !bridge.world.startsWith("GB_")) return;
        String action=null,reason=null;
        String title=translation(screen.getTitle());
        var type=screen.getClass().getSimpleName();
        if (screen instanceof net.minecraft.client.gui.screens.BackupConfirmScreen && flag(bridge.config,"reopen",false))
            action="selectWorld.backupJoinConfirmButton";
        else if(type.equals("ConfirmExperimentalFeaturesScreen") && title.equals("selectWorld.experimental.title")) action="gui.proceed";
        else if(screen instanceof net.minecraft.client.gui.screens.ConfirmScreen && title.equals("selectWorld.warning.experimental.title")) action="gui.yes";
        else if(Set.of("DatapackLoadFailureScreen","ErrorScreen","DisconnectedScreen","AlertScreen","IncompatiblePacksScreen").contains(type)
              || screen instanceof net.minecraft.client.gui.screens.ConfirmScreen || screen instanceof TitleScreen && startupTicks>500)
            reason=type+": "+screen.getNarrationMessage().getString();
        if(action==null && reason==null) return;
        if(action!=null && !flag(bridge.config,"autoScreens",true)) reason="Manual screen handling requested";
        if(reason==null) {
            for(var item:screen.children()) {
                if(item instanceof net.minecraft.client.gui.components.Button btn && translation(btn.getMessage()).equals(action)) {
                    if(!btn.active) return;
                    handled.add(screen);
                    decisions.add(obj("type",type,"action",action,"at",startupTicks));
                    try {write(bridge.io.resolve("startup.json"),obj("stage",type,"history",decisions));}
                    catch(Exception ex){GameBridge.LOG.warn("startup log",ex);}
                    btn.onPress();
                    return;
                }
            }
            reason="No recognized safe action on "+type;
        }
        handled.add(screen);
        decisions.add(obj("type",type,"title",title,"reason",reason));
        try {write(bridge.io.resolve("startup-failure.json"),obj("stage",type,"reason",reason,"history",decisions));}
        catch(Exception ex){GameBridge.LOG.warn("startup log",ex);}
    }
    void quit() {
        var mc=Minecraft.getInstance();
        mc.execute(mc::stop);
    }
}
