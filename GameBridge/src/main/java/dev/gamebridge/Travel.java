package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import java.nio.file.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.*;
import net.minecraft.core.particles.SimpleParticleType;
import net.minecraft.network.chat.Component;
import net.minecraft.network.protocol.game.ClientboundSetTitleTextPacket;
import net.minecraft.resources.*;
import net.minecraft.server.level.*;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.*;
import net.minecraft.world.entity.*;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.*;
import net.minecraft.world.phys.Vec3;
import static dev.gamebridge.Jsons.*;

/** Server-side dimension binding. No reset, time change or template installation on entry. */
final class Travel {
    private final Lab lab;
    private record Space(Vec3 center, Arena arena, Players players, Map<String,Entity> actors) {}
    private final Map<ServerLevel,Space> parked=new HashMap<>();
    private final Path centers;
    private final JsonObject saved;
    private ServerBossEvent testBar;
    Travel(Lab lab) {
        this.lab=lab;
        centers=lab.bridge.io.getParent().resolve("origins.json");
        try {
            saved=Files.isRegularFile(centers)?JsonParser.parseString(Files.readString(centers)).getAsJsonObject():new JsonObject();
        } catch(Exception ex){throw new IllegalStateException("Cannot read lab origins",ex);}
        ORIGIN=previous(lab.level,lab.observer.position());
    }
    static String name(ServerLevel w){return w.dimension().location().toString();}
    private Vec3 previous(ServerLevel w,Vec3 fallback) {
        if (saved.has(name(w))) return xyz(saved,name(w),30000000);
        return w==w.getServer().overworld() && !"none".equals(opt(WorldSetup.config(lab.bridge),"arena","reef"))?HOME:center(w,fallback);
    }
    private Vec3 center(ServerLevel w, Vec3 point) {
        return new Vec3(Math.floor(point.x)+.5,Math.clamp(Math.floor(point.y),w.getMinBuildHeight()+3,w.getMaxBuildHeight()-17),Math.floor(point.z)+.5);
    }
    void validateCenter(ServerLevel w,Vec3 center){
        var pos=BlockPos.containing(center);
        check(w.isInWorldBounds(pos.offset(-22,-3,-22)) && w.isInWorldBounds(pos.offset(22,16,22)) &&
              w.getWorldBorder().isWithinBounds(pos.offset(-22,-3,-22)) && w.getWorldBorder().isWithinBounds(pos.offset(22,16,22)),
              "Arena outside world bounds. Teleport inward first.");
    }
    void remember(){
        saved.add(name(lab.level),GSON.toJsonTree(vec(ORIGIN)));
        try {write(centers,saved);} catch(Exception ex){throw new IllegalStateException("Cannot save arena origin",ex);}
    }
    void bind(ServerPlayer host){
        var old=lab.level;
        var next=host.serverLevel();
        lab.observer=host;
        if (old==next) return;
        lab.bridge.collect();
        parked.put(old,new Space(ORIGIN,lab.arena,lab.players,lab.actors));
        var current=parked.remove(next);
        lab.level=next;
        ORIGIN=current==null?previous(next,host.position()):current.center();
        lab.actors=current==null?new LinkedHashMap<>():current.actors();
        lab.arena=current==null?new Arena(lab):current.arena();
        lab.players=current==null?new Players(lab):current.players();
        lab.actors.entrySet().removeIf(e->e.getValue().isRemoved() || e.getValue().level()!=next);
        for (var e:next.getAllEntities()) for (String tag:e.getTags())
            if (tag.startsWith("gb.actor.") && !e.isRemoved()) lab.actors.putIfAbsent(tag.substring(9),e);
        remember();
        lab.bridge.view.rebind();
        lab.trace.record("dimension.changed",host,obj("from",name(old),"to",name(next),"worldPos",vec(host.position()),"origin",vec(ORIGIN)));
    }
    boolean overlaps(ServerLevel w, BlockPos p, BlockPos q) {
        Vec3 v=w==lab.level?ORIGIN:parked.containsKey(w)?parked.get(w).center():w==lab.level.getServer().overworld()?HOME:null;
        if(v==null) return false;
        var b=BlockPos.containing(v);
        return q.getX()>=b.getX()-22 && q.getZ()>=b.getZ()-22 && p.getX()<=b.getX()+22 &&
            p.getZ()<=b.getZ()+22 && q.getY()>=b.getY()-3 && p.getY()<=b.getY()+16;
    }
    void close(){
        if (testBar!=null) testBar.removeAllPlayers();
        lab.bridge.view.releaseInput();
        for(var s:parked.values()) s.players.clear();
    }
    JsonObject travel(String op,JsonObject a) {
        var server=lab.level.getServer();
        boolean enter=op.equals("dimension");
        var dest=lab.level;
        if(enter){
            var action=opt(a,"action","list");
            if(action.equals("list")) return obj("current",name(dest),"dimensions",server.levelKeys().stream().map(k->k.location().toString()).sorted().toList());
            check(action.equals("enter"),"Expected list or enter");
            var key=ResourceLocation.parse(str(a,"dimension"));
            dest=server.getLevel(ResourceKey.create(Registries.DIMENSION,key));
            check(dest!=null,"Unavailable dimension "+key+". Check dimension list.");
        }
        var host=lab.observer;
        Vec3 at=a.has("pos")?xyz(a,"pos",30000000):parked.containsKey(dest)?parked.get(dest).center():previous(dest,ORIGIN);
        check(dest.isInWorldBounds(BlockPos.containing(at)) && dest.getWorldBorder().isWithinBounds(BlockPos.containing(at)),"Teleport outside target dimension");
        var yaw=(float)num(a,"yaw",-360,360,host.getYRot());
        var pitch=(float)num(a,"pitch",-90,90,host.getXRot());
        boolean anchor=flag(a,"anchor",a.has("pos"));
        var from=name(lab.level);
        dest.getChunkAt(BlockPos.containing(at));
        host.teleportTo(dest,at.x,at.y,at.z,yaw,pitch);
        check(host.serverLevel()==dest,"Travel cancelled by a game rule or mod");
        host.setDeltaMovement(Vec3.ZERO);
        host.resetFallDistance();
        bind(host);
        if(anchor){
            ORIGIN=center(dest,host.position());
            remember();
        }
        var result=obj("from",from,"dimension",name(dest),"worldPos",vec(host.position()),"origin",vec(ORIGIN),
                    "blockOrigin",CheckedTemplate.point(Arena.base()),"space","world","context",lab.context());
        lab.trace.record("observer.teleport",host,result.deepCopy());
        return result;
    }
    JsonObject control(String op, JsonObject a) {
        var p=lab.observer;
        var w=lab.level;
        String action=str(a,"action");
        if(op.equals("stimulus")) {
            var at=a.has("pos")?pos(a,"pos"):p.position();
            switch(action) {
                case "particle" -> {
                    var t=BuiltInRegistries.PARTICLE_TYPE.getOptional(ResourceLocation.parse(str(a,"type"))).orElseThrow();
                    check(t instanceof SimpleParticleType,"Only simple particle types supported");
                    w.sendParticles((SimpleParticleType)t,at.x,at.y,at.z,integer(a,"count",1,256,1),.03,.03,.03,0);
                }
                case "sound" -> {
                    var id=ResourceLocation.parse(str(a,"type"));
                    check(!id.getPath().startsWith("music"),"Use a non-musical test effect");
                    var sound=id.toString().equals("gamebridge:probe")?net.minecraft.sounds.SoundEvent.createVariableRangeEvent(id):BuiltInRegistries.SOUND_EVENT.getOptional(id).orElseThrow();
                    w.playSound(null,at.x,at.y,at.z,sound,SoundSource.BLOCKS,(float)num(a,"volume",0,1,.5),1f);
                }
                case "bar" -> {
                    if(testBar!=null) testBar.removeAllPlayers();
                    testBar=new ServerBossEvent(Component.literal(opt(a,"text","Lab")),BossEvent.BossBarColor.PURPLE,BossEvent.BossBarOverlay.PROGRESS);
                    testBar.setProgress((float)num(a,"progress",0,1,.5));
                    if(flag(a,"visible",true)) testBar.addPlayer(p);
                }
                case "title" -> p.connection.send(new ClientboundSetTitleTextPacket(Component.literal(str(a,"text"))));
                case "tip" -> p.displayClientMessage(Component.literal(str(a,"text")),true);
                default -> throw new IllegalArgumentException("Unsupported stimulus");
            }
            return obj("sent",action,"observed",false);
        }
        switch(action) {
            case "mode" -> {
                var mode=GameType.byName(str(a,"mode"),null);
                check(mode!=null,"Unknown game mode");
                p.setGameMode(mode);
                lab.bridge.view.releaseInput();
            }
            case "give" -> {
                String hand=opt(a,"hand","main");
                check(Set.of("main","off").contains(hand),"hand must be main or off");
                var item=BuiltInRegistries.ITEM.getOptional(ResourceLocation.parse(str(a,"type"))).orElseThrow();
                var stack=new ItemStack(item);
                stack.setCount(integer(a,"count",0,stack.getMaxStackSize(),1));
                p.setItemInHand(hand.equals("main")?InteractionHand.MAIN_HAND:InteractionHand.OFF_HAND,stack);
                p.inventoryMenu.broadcastChanges();
            }
            case "fly" -> {
                check(p.getAbilities().mayfly,"Current game mode cannot fly");
                p.getAbilities().flying=flag(a,"enabled",true);p.onUpdateAbilities();
            }
            case "ride" -> check(p.startRiding(lab.find(str(a,"target")),true),"Cannot mount target");
            case "dismount" -> p.stopRiding();
            case "state" -> {}
            default -> throw new IllegalArgumentException("Unknown control action");
        }
        lab.trace.record("observer."+action,p,a);
        var result=lab.describe(p);
        result.addProperty("mode",p.gameMode.getGameModeForPlayer().getName());
        result.addProperty("flying",p.getAbilities().flying);
        return result;
    }
}
