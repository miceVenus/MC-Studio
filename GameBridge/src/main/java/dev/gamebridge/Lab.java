package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.*;
import net.minecraft.world.entity.*;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.*;
import net.minecraft.world.phys.*;
import static dev.gamebridge.Jsons.*;

/** All mutating operations run on the integrated server thread, at a simulation boundary. */
final class Lab {
    private static final String TAG="gb.actor.";
    final GameBridge bridge;
    volatile ServerLevel level;
    ServerPlayer observer;
    Map<String,Entity> actors=new LinkedHashMap<>();
    Arena arena;
    final Travel travel;
    final Trace trace;
    TakeProbe take;
    final GridSampler grid;
    final LayoutArea layout;
    Players players;
    long originTime;

    Lab(GameBridge bridge,ServerLevel level,ServerPlayer observer) {
        this.bridge=bridge;
        this.level=level;
        this.observer=observer;
        arena=new Arena(this);
        players=new Players(this);
        travel=new Travel(this);
        trace=new Trace(this);
        grid=new GridSampler(this);
        layout=new LayoutArea(this);
    }

    void init(boolean reopen) {
        var server=level.getServer();
        var cfg=WorldSetup.config(bridge);
        String style=opt(cfg,"arena","reef");
        if (!reopen && !style.equals("none")) {
            arena.loadChunks();
            reset(style);
            observer.connection.teleport(ORIGIN.x+7,ORIGIN.y+(observer.isSpectator()?5:0),ORIGIN.z+8,140,20);
        } else {
            originTime=level.getGameTime();
            server.tickRateManager().setFrozen(true);
            for (var e:level.getAllEntities()) for (String t:e.getTags())
                if (t.startsWith(TAG) && !e.isRemoved()) actors.put(t.substring(TAG.length()),e);
        }
        travel.remember();
        if(!reopen) server.tickRateManager().setFrozen(flag(cfg,"frozen",true));
    }
    void reset(String style) {
        check(Set.of("reef","flat").contains(style),"Unknown arena style");
        travel.validateCenter(level,ORIGIN);
        bridge.view.releaseInput();
        var manager=level.getServer().tickRateManager();
        manager.stopStepping();
        manager.setFrozen(true);
        trace.clear();
        players.clear();
        for (var e:actors.values()) if (!(e instanceof ServerPlayer)) e.discard();
        actors.clear();
        level.getEntities(observer,new AABB(ORIGIN,ORIGIN).inflate(26,20,26),
                e->!(e instanceof ServerPlayer)).forEach(Entity::discard);
        arena.reset(style);
        setDayTime(5500);
        level.setWeatherParameters(24000,0,false,false);
        originTime=level.getGameTime();
    }
    private void setDayTime(int value) {
        level.setDayTime(value);
        observer.connection.send(new net.minecraft.network.protocol.game.ClientboundSetTimePacket(
                level.getGameTime(),value,false));
    }
    void shutdown() {
        travel.close();
        grid.stop("lab stopped");
        trace.clear();
        players.clear();
        level.getServer().saveEverything(true,true,true);
    }
    void beforeStep() {
        trace.inputTick=true;
        try {
            if(take!=null)take.update(true);
            players.tick();
        }
        finally {trace.inputTick=false;}
    }
    void afterStep() {
        if(take!=null)take.update(false);
        trace.sample();
    }
    long time() {return level.getGameTime()-originTime;}
    String key(Entity who) {
        if (who==null) return "";
        if (who==observer) return "observer";
        for (var pair:actors.entrySet()) if (pair.getValue()==who) return pair.getKey();
        return who.getStringUUID();
    }
    Entity find(String name) {
        var e=name.equals("observer")?observer:actors.get(name);
        check(e!=null && !e.isRemoved() && e.level()==level,"Unknown actor "+name+" in "+level.dimension().location());
        return e;
    }
    private String newId(JsonObject a) {
        String id=label(a,"id");
        check(!id.equals("observer") && !actors.containsKey(id),"Duplicate or reserved id "+id);
        check(actors.size()<128,"Actor limit reached");
        return id;
    }
    private void track(String name,Entity e) {
        if (!(e instanceof ServerPlayer)) {
            for (String t:new HashSet<>(e.getTags())) if (t.startsWith(TAG)) e.removeTag(t);
            e.addTag(TAG+name);
        }
        actors.put(name,e);
        trace.record("actor",e,obj("type",type(e),"pos",relative(e.position())));
    }
    static String type(Entity e) {return BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString();}

    JsonObject context() {
        return obj("session",str(bridge.config,"session"),"world",bridge.world,
                   "dimension",level.dimension().location().toString(),"seq",trace.sequence(),
                   "traceId",trace.scope,"caseTick",trace.caseTick(),"tick",time(),"gameTime",level.getGameTime());
    }

    JsonObject status() {
        var s=level.getServer();
        return obj("protocol",1,"worldSettings",WorldSetup.read(this),"preset",opt(WorldSetup.config(bridge),"preset","laboratory"),"level",bridge.world,"seed",level.getSeed(),"tick",time(),"gameTime",level.getGameTime(),
                "dayTime",level.getDayTime(),"origin",vec(ORIGIN),"frozen",s.tickRateManager().isFrozen(),
                "plugins",bridge.plugins.keySet(),"actors",actors.keySet(),"fps",bridge.view.fps,
                "session",str(bridge.config,"session"),"dimension",level.dimension().location().toString(),
                "seedText",Long.toString(level.getSeed()),"observer",observer.getStringUUID(),
                "renderFrame",bridge.view.frameNumber(),"blockOrigin",CheckedTemplate.point(Arena.base()),"capabilities",bridge.capabilities(),
                "observerWorld",vec(observer.position()),"audio",opt(bridge.config,"audio","muted"),
                "minecraft",net.minecraft.SharedConstants.getCurrentVersion().getName(),
                "loader",net.neoforged.fml.ModList.get().getModContainerById("neoforge").map(m->m.getModInfo().getVersion().toString()).orElse("unknown"),
                "mspt",s.getAverageTickTimeNanos()/1e6,"profile",str(bridge.config,"profile"),
                "simulationRate",s.tickRateManager().tickrate(),"weather",level.isRaining()?"rain":"clear");
    }

    JsonObject describe(Entity e) {
        var data=obj("id",key(e),"type",type(e),"uuid",e.getStringUUID(),"network",e.getId(),
            "alive",e.isAlive(),"removed",e.isRemoved(),"pos",relative(e.position()),"velocity",vec(e.getDeltaMovement()),
            "worldPos",vec(e.position()),"dimension",e.level().dimension().location().toString(),"onGround",e.onGround(),
            "passenger",e.isPassenger(),"sprinting",e.isSprinting(),"tags",e.getTags(),"name",e.getName().getString(),
            "box",box(e.getBoundingBox()),"age",e.tickCount,"yaw",e.getYRot(),"pitch",e.getXRot());
        if(e.getVehicle()!=null)data.add("vehicle",obj("type",type(e.getVehicle()),"uuid",e.getVehicle().getStringUUID()));
        if (e instanceof LivingEntity l) {
            data.addProperty("hp",l.getHealth());
            data.addProperty("maxHp",l.getMaxHealth());
            data.addProperty("armor",l.getArmorValue());
            data.addProperty("absorption",l.getAbsorptionAmount());
            data.addProperty("invulnerableTicks",l.invulnerableTime);
            data.addProperty("held",BuiltInRegistries.ITEM.getKey(l.getMainHandItem().getItem()).toString());
            data.addProperty("count",l.getMainHandItem().getCount());
            data.addProperty("offhand",BuiltInRegistries.ITEM.getKey(l.getOffhandItem().getItem()).toString());
            data.addProperty("offCount",l.getOffhandItem().getCount());
            data.addProperty("using",l.isUsingItem());
            data.addProperty("gliding",l.isFallFlying());
            data.addProperty("blocking",l.isBlocking());
            data.add("effects",GSON.toJsonTree(l.getActiveEffects().stream().map(Object::toString).toList()));
        }
        if (e instanceof Mob m) {
            data.addProperty("target",key(m.getTarget()));
            data.addProperty("ai",!m.isNoAi());
            var path=m.getNavigation().getPath();
            if (path!=null && !path.isDone()) {
                var points=new JsonArray();
                for(int n=path.getNextNodeIndex(); n<path.getNodeCount() && points.size()<48;n++)
                    points.add(GSON.toJsonTree(relative(path.getEntityPosAtNode(m,n))));
                data.add("path",points);
            }
        }
        var fn=bridge.plugins.get(BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).getNamespace());
        if (fn!=null) data.add("state",fn.apply(e,obj("action","observe")));
        return data;
    }
    JsonObject snapshot() {
        var map=new JsonObject();
        actors.forEach((id,e)->map.add(id,describe(e)));
        return map;
    }

    JsonObject spawn(JsonObject a,Vec3 where) {
        String id=newId(a);
        var kind=BuiltInRegistries.ENTITY_TYPE.getOptional(ResourceLocation.parse(str(a,"type")))
                .orElseThrow(()->new IllegalArgumentException("Unknown entity type"));
        Entity e=kind.create(level);
        check(e!=null && !(e instanceof ServerPlayer),"Cannot create type");
        check(!flag(a,"livingOnly",false) || e instanceof LivingEntity,"Expected a living layout subject");
        move(e,where,a);
        if (e instanceof Mob m) {
            m.setPersistenceRequired();
            m.setNoAi(!flag(a,"ai",true));
        }
        check(!flag(a,"checkSpace",true) || level.noCollision(e),"Spawn obstructed");
        check(level.addFreshEntity(e),"Spawn rejected");
        track(id,e);
        return describe(e);
    }
    void move(Entity e,Vec3 where,JsonObject a) {
        float yaw=(float)num(a,"yaw",-360,360,e.getYRot());
        float pitch=(float)num(a,"pitch",-90,90,e.getXRot());
        if (e==observer) observer.connection.teleport(where.x,where.y,where.z,yaw,pitch);
        else e.moveTo(where,yaw,pitch);
        e.setYHeadRot(yaw);
        e.setYBodyRot(yaw);
        e.setDeltaMovement(Vec3.ZERO);
        e.resetFallDistance();
        e.hasImpulse=true;
    }
    private JsonObject modify(Entity e,JsonObject a) {
        if (a.has("ai") && e instanceof Mob m) m.setNoAi(!flag(a,"ai",true));
        if (a.has("gravity")) e.setNoGravity(!flag(a,"gravity",true));
        if (a.has("invulnerable")) e.setInvulnerable(flag(a,"invulnerable",false));
        if (a.has("velocity")) {e.setDeltaMovement(xyz(a,"velocity",4));e.hasImpulse=true;}
        if (e instanceof LivingEntity l) {
            if (a.has("attribute")) {
                var key=BuiltInRegistries.ATTRIBUTE.getHolder(ResourceLocation.parse(str(a,"attribute"))).orElseThrow();
                var inst=l.getAttribute(key);
                check(inst!=null && a.has("value"),"Missing attribute or value");
                inst.setBaseValue(num(a,"value",-10000,10000,0));
            }
            if (a.has("hp")) l.setHealth((float)num(a,"hp",.01,l.getMaxHealth(),1));
            if (a.has("equipment")) {
                for (var entry:a.getAsJsonObject("equipment").entrySet()) {
                    var spec=entry.getValue();
                    String type=spec.isJsonObject()?str(spec.getAsJsonObject(),"type"):spec.getAsString();
                    var item=BuiltInRegistries.ITEM.getOptional(ResourceLocation.parse(type)).orElseThrow();
                    var slot=EquipmentSlot.byName(entry.getKey());
                    var stack=new ItemStack(item);
                    if (spec.isJsonObject()) stack.setCount(integer(spec.getAsJsonObject(),"count",1,stack.getMaxStackSize(),1));
                    l.setItemSlot(slot,stack);
                }
            }
        }
        trace.record("modify",e,a);
        return describe(e);
    }
    private JsonObject plugin(JsonObject a) {
        var fn=bridge.plugins.get(label(a,"plugin"));
        check(fn!=null,"Missing server plugin "+str(a,"plugin")+" in "+str(bridge.config,"profile")+
              ". Installed: "+bridge.plugins.keySet()+". Query status.capabilities or install its lab adapter.");
        Entity subject=a.has("id")?find(str(a,"id")):observer;
        String tag=a.has("as")?newId(obj("id",a.get("as"))):null;
        var args=a.deepCopy();
        if (a.has("target")) args.addProperty("targetUuid",find(str(a,"target")).getStringUUID());
        if (a.has("pos")) args.add("worldPos",GSON.toJsonTree(vec(pos(a,"pos"))));
        var result=fn.apply(subject,args);
        if (tag!=null && result.has("spawnedUuid")) {
            var found=level.getEntity(UUID.fromString(str(result,"spawnedUuid")));
            check(found!=null && !actors.containsValue(found),"New entity not available");
            track(tag,found);
        }
        return result;
    }

    JsonObject command(String op,JsonObject a) throws Exception {
        var server=level.getServer();
        var tm=server.tickRateManager();
        return switch(op) {
            case "help" -> obj("operations",List.of("status","reset","freeze","step","speed","resume","time","weather","profile_frames",
                "spawn","player","act","move","modify","remove","hurt","inspect","list","attach","plugin",
                "block","region","camera","photo","trace","events","take_probe","prop_timeline","save","stop","grid","layout",
                "dimension","teleport","control","input","observe","stimulus"));
            case "control","stimulus" -> travel.control(op,a);
            case "grid" -> grid.command(a);
            case "layout" -> layout.command(a);
            case "status" -> status();
            case "checkpoint" -> {
                var actorStates=obj();
                actors.forEach((name,e)->{
                    if(!e.isRemoved()) actorStates.add(name,obj("uuid",e.getStringUUID(),"type",type(e),"pos",vec(e.position()),
                        "hp",e instanceof LivingEntity l?l.getHealth():null,"data",e.getPersistentData().toString()));
                });
                var p=describe(observer);
                p.addProperty("inventory",observer.getInventory().save(new net.minecraft.nbt.ListTag()).toString());
                p.addProperty("food",observer.getFoodData().getFoodLevel());
                var versions=obj();
                for(var mod:net.neoforged.fml.ModList.get().getMods()) versions.addProperty(mod.getModId(),mod.getVersion().toString());
                yield obj("player",p,"actors",actorStates,"gameTime",level.getGameTime(),"dayTime",level.getDayTime(),
                    "rain",level.isRaining(),"thunder",level.isThundering(),"versions",versions,"seed",Long.toString(level.getSeed()),
                    "settings",WorldSetup.read(this).get("effective"));
            }
            case "reset" -> {reset(opt(a,"style","reef"));yield status();}
            case "freeze","resume" -> {tm.stopStepping();tm.setFrozen(op.equals("freeze"));yield status();}
            case "time" -> {setDayTime(integer(a,"value",0,23999,6000));yield status();}
            case "weather" -> {
                boolean rain=flag(a,"rain",false);
                level.setWeatherParameters(rain?0:24000,rain?24000:0,rain,flag(a,"thunder",false));
                yield status();
            }
            case "save" -> obj("saved",server.saveEverything(true,true,true),"tick",time());
            case "block","region" -> arena.command(op,a);
            case "spawn" -> spawn(a,pos(a,"pos"));
            case "attach" -> {
                String id=newId(a);
                Entity e=level.getEntity(UUID.fromString(str(a,"uuid")));
                check(e!=null && !(e instanceof ServerPlayer) && e.isAlive() && !actors.containsValue(e)
                      && e.position().distanceToSqr(ORIGIN)<32*32,"Expected untracked nearby entity");
                if(flag(a,"transient",false)) actors.put(id,e);
                else track(id,e);
                yield describe(e);
            }
            case "player" -> {
                String id=newId(a);
                ServerPlayer p=players.create(id,a);
                track(id,p);
                yield describe(p);
            }
            case "act" -> players.act(a);
            case "inspect" -> a.has("id")?describe(find(str(a,"id"))):snapshot();
            case "list" -> {
                var list=new JsonArray();
                for (var e:level.getEntities(observer,new AABB(ORIGIN,ORIGIN).inflate(num(a,"range",.1,32,20))))
                    if (!a.has("type")||str(a,"type").equals(type(e))) list.add(describe(e));
                yield obj("entities",list,"count",list.size());
            }
            case "move" -> {
                var e=find(str(a,"id"));
                move(e,pos(a,"pos"),a);
                trace.record("move",e,obj("pos",relative(e.position())));
                yield describe(e);
            }
            case "modify" -> modify(find(str(a,"id")),a);
            case "remove" -> {
                Entity e=find(str(a,"id"));
                check(e!=observer,"Cannot remove observer");
                if (e instanceof ServerPlayer p) players.remove(p); else e.discard();
                actors.remove(str(a,"id"));
                yield obj("removed",true);
            }
            case "hurt" -> {
                Entity e=find(str(a,"id"));
                check(e!=observer,"Cannot hurt observer");
                var damage=level.damageSources().generic();
                if (a.has("source")) {
                    var from=find(str(a,"source"));
                    if (from instanceof ServerPlayer p) damage=level.damageSources().playerAttack(p);
                    else if (from instanceof LivingEntity l) damage=level.damageSources().mobAttack(l);
                }
                boolean applied=e.hurt(damage,(float)num(a,"amount",.01,100000,1));
                yield obj("applied",applied,"entity",describe(e));
            }
            case "plugin" -> plugin(a);
            case "take_probe" -> TakeProbe.command(this,a);
            case "prop_timeline" -> {
                var fn=bridge.propTimelines.get(str(a,"plugin"));
                check(fn!=null,"Missing PropStudio timeline. Load a matching --lab or --timeline build.");
                var args=a.deepCopy();
                if (a.has("pos")) {
                    check(!a.has("worldPos"),"Use pos or worldPos");
                    args.add("worldPos",GSON.toJsonTree(vec(Vec3.atLowerCornerOf(Arena.at(a,"pos")))));
                }
                yield fn.apply(observer,args);
            }
            case "trace" -> trace.start(a);
            case "events" -> trace.page(a);
            default -> throw new IllegalArgumentException("Unknown operation: "+op);
        };
    }
}
