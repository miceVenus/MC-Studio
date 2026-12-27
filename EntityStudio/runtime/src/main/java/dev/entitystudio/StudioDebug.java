package dev.entitystudio;

import com.google.gson.*;
import java.util.UUID;
import java.util.function.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.entity.*;
import net.minecraft.world.phys.Vec3;
import net.neoforged.fml.*;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;

/** Optional IMC adapter. A normal install does not bind any control endpoint. */
final class StudioDebug {
    private static final Gson JSON=new Gson();
    private static volatile BiConsumer<Entity,JsonObject> sink;
    static void connect(InterModEnqueueEvent event) {
        if (System.getProperty("gamebridge.session")==null || !ModList.get().isLoaded("gamebridge")) return;
        Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>> provider=
                listener->{sink=listener;return StudioDebug::request;};
        InterModComms.sendTo("gamebridge","lab.v1",()->provider);
        InterModComms.sendTo("gamebridge","lab.capabilities.v1",()->fields(
                "version",1,"spaces",java.util.List.of("arena","world","entity","bone"),
                "actions",java.util.List.of("observe","placement","manual","boss","play","cast","switch",
                        "cancel","target","tune","probe","visual"),
                "limits",fields("subject","StudioMob","serverOnly",true)));
    }
    private static JsonObject fields(Object... args) {
        var out=new JsonObject();
        for (int i=0;i<args.length;i+=2) out.add((String)args[i],JSON.toJsonTree(args[i+1]));
        return out;
    }
    private static double[] xyz(Vec3 vector) {return new double[]{vector.x,vector.y,vector.z};}
    private static JsonObject anchor(RigPose.Anchor a) {
        return fields("position",xyz(a.position()),"right",xyz(a.right()),"up",xyz(a.up()),"forward",xyz(a.forward()));
    }
    static void emit(StudioMob mob,String event,Object... info) {
        if (sink==null) return;
        JsonObject data=fields(info);
        data.addProperty("event",event);
        data.addProperty("entityUUID",mob.getStringUUID());
        data.addProperty("entity",mob.def.id());
        data.addProperty("revision",mob.def.revision());
        sink.accept(mob,data);
    }
    private static Object region(RigPose.Region r) {
        var spec=r.spec();
        return fields("kind",spec.kind(),"socket",spec.socket(),"space","world","units","block",
                "anchor",anchor(r.anchor()),"radius",spec.radius()/16.0,"shapePx",spec,
                "path",r.path().stream().map(StudioDebug::xyz).toList());
    }
    static void timeline(StudioMob m,Definition.Cue cue,RigPose.Anchor a) {
        if (sink==null) return;
        var contact=cue.volume()!=null && ("warning".equals(cue.action()) || "damage".equals(cue.action())) ?
                m.impactRegion().map(StudioDebug::region).orElse(null):null;
        emit(m,"timeline","cast",m.casts,"clip",m.animationClip(),"frame",m.frame(),"stage",m.castStage(),
                "sourceTick",cue.tick(),"cue",cue,"space","world","position",xyz(a.position()),
                "axes",new double[][]{xyz(a.right()),xyz(a.up()),xyz(a.forward())},"contact",contact,
                "feet",xyz(m.position()),"yaw",m.heading(),"aim",xyz(m.center()));
    }
    private static double number(JsonObject a,String key,double fallback,double min,double max,boolean whole) {
        if (!a.has(key)) return fallback;
        var value=a.getAsJsonPrimitive(key);
        double n=value.getAsDouble();
        if (!value.isNumber() || !Double.isFinite(n) || n<min || n>max || (whole && n!=(int)n))
            throw new IllegalArgumentException("Bad "+key);
        return n;
    }

    private static JsonObject request(Entity subject,JsonObject a) {
        String op=a.get("action").getAsString();
        if (op.equals("placement")) {
            ServerLevel w=(ServerLevel)subject.level();
            var entry=EntityStudio.SPECIES.get(a.get("type").getAsString());
            var pos=a.getAsJsonArray("worldPos");
            var block=BlockPos.containing(pos.get(0).getAsDouble(),pos.get(1).getAsDouble(),pos.get(2).getAsDouble());
            var type=entry.type().get();
            boolean allowed=SpawnPlacements.checkSpawnRules(type,w,MobSpawnType.NATURAL,block,w.random);
            var registry=w.registryAccess().registryOrThrow(Registries.BIOME);
            var pools=entry.def().spawn().biomes().stream().filter(key->registry.getOptional(ResourceLocation.parse(key))
                    .map(b->b.getMobSettings().getMobs(type.getCategory()).unwrap().stream()
                            .anyMatch(spawn->spawn.type==type)).orElse(false)).toList();
            return fields("allowed",allowed,"biomePools",pools,"localBiome",
                    w.getBiome(block).unwrapKey().orElseThrow().location().toString());
        }
        if (!(subject instanceof StudioMob m)) throw new IllegalArgumentException("Expected an EntityStudio mob");
        if (op.equals("visual")) {
            var c=m.position().add(m.decalOffset());
            return fields("frame",m.frame(),"hit",m.hit(),"phase",m.phase(),"stage",m.stage(),"radius",m.radius(),
                    "renderedFrame",m.renderedFrame,"pose",m.renderedPose,"decal",m.drawnWarning,
                    "clip",m.animationClip(),"warningFrom",m.warningFrom(),
                    "heading",m.heading(),"center",new double[]{c.x,c.y,c.z});
        }
        ServerLevel level=(ServerLevel)m.level();
        switch(op) {
            case "boss" -> {
                if (m.def.boss()==null) throw new IllegalArgumentException("No boss definition");
                m.enableBoss();
            }
            case "manual" -> m.manual=a.get("enabled").getAsBoolean();
            case "cancel" -> {
                if (!m.cancelCast()) throw new IllegalArgumentException("No active action");
            }
            case "play" -> {
                if (!m.playOnce(a.get("clip").getAsString()))
                    throw new IllegalArgumentException("Expected an idle living mob and a non-combat clip");
            }
            case "tune" -> {
                var t=m.tuning;
                m.tuning=new StudioMob.Tuning((int)number(a,"hit",t.hit(),1,200,true),
                        (int)number(a,"recovery",t.recovery(),1,1200,true),
                        (int)number(a,"cooldown",t.cooldown(),0,1200,true),
                        (float)number(a,"damage",t.damage(),0,2048,false),
                        (float)number(a,"radius",t.radius(),.1,12,false));
                emit(m,"tune","next",m.tuning);
            }
            case "cast","switch","target" -> {
                var e=level.getEntity(UUID.fromString(a.get("targetUuid").getAsString()));
                if (!(e instanceof LivingEntity l)) throw new IllegalArgumentException("Expected a living target");
                if (op.equals("target")) m.setTarget(l);
                else if (op.equals("switch")) {
                    if (!m.switchCast(a.get("clip").getAsString(),l))
                        throw new IllegalArgumentException("Invalid replacement clip or target");
                }
                else if (!m.tryCast(a.has("clip")?a.get("clip").getAsString():m.def.attack().clip(),
                        l,a.has("force") && a.get("force").getAsBoolean()))
                    throw new IllegalArgumentException("Not ready, already casting or invalid target");
            }
            case "probe" -> {
                String clip=a.has("clip")?a.get("clip").getAsString():m.animationClip();
                var anim=m.def.clips().get(clip);
                if (anim==null) throw new IllegalArgumentException("Unknown clip");
                double t=number(a,"tick",a.has("clip")?0:m.animationTime(0),0,anim.length(),false);
                var pose=(!a.has("clip") && !a.has("tick"))?m.pose(0):m.poseAt(clip,t);
                var sockets=new JsonObject();
                for(String name:m.def.sockets().keySet()) sockets.add(name,anchor(pose.socket(name)));
                sockets.add("$root",anchor(pose.socket("$root")));
                sockets.add("$aim",anchor(pose.socket("$aim")));
                if (a.has("socket")) {
                    String name=a.get("socket").getAsString();
                    if(!sockets.has(name)) throw new IllegalArgumentException("Unknown socket");
                    sockets=fields(name,sockets.get(name));
                }
                var volumes=new JsonObject();
                for(String name:m.def.volumes().keySet()) {
                    if(a.has("volume") && !a.get("volume").getAsString().equals(name)) continue;
                    var region=pose.region(name);
                    if (region.isEmpty()) volumes.add(name,fields("active",false));
                    else {
                        var r=region.get();
                        volumes.add(name,fields("active",true,"anchor",anchor(r.anchor()),
                                "path",r.path().stream().map(StudioDebug::xyz).toList()));
                    }
                }
                if(a.has("volume") && volumes.size()==0) throw new IllegalArgumentException("Unknown volume");
                return fields("clip",clip,"tick",t,"sockets",sockets,"volumes",volumes,"revision",m.def.revision());
            }
            case "observe" -> {}
            default -> throw new IllegalArgumentException("Unknown EntityStudio action "+op);
        }
        var c=m.center();
        return fields("frame",m.frame(),"phase",m.phase(),"hit",m.hit(),"end",m.end(),"radius",m.radius(),"stage",m.stage(),
                "casts",m.casts,"castStage",m.castStage(),"cooldown",m.cooldown,"manual",m.manual,"tuning",m.tuning,
                "clip",m.animationClip(),"warningFrom",m.warningFrom(),"pose",m.animationTime(0),"heading",m.heading(),
                "center",new double[]{c.x,c.y,c.z},"revision",m.def.revision());
    }
}
