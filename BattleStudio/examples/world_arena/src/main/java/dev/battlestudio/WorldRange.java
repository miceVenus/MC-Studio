package dev.battlestudio;

import com.google.gson.*;
import java.io.ByteArrayInputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.function.*;
import net.minecraft.core.BlockPos;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.EntityType;
import net.minecraft.world.entity.ai.attributes.AttributeModifier;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.animal.Sheep;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructurePlaceSettings;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructureTemplate;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.InterModComms;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.tick.ServerTickEvent;

/** Limited to the 0-degree WorldStudio 05 fixture. Never attached to a normal game. */
@Mod("battlerange")
public final class WorldRange {
    private static final Gson JSON = new GsonBuilder().serializeNulls().create();
    private static final Vec3 BASE = new Vec3(128.5,80,-159.5);
    private static final BlockPos SLOT = new BlockPos(127,80,-150);
    private static final String PATCH = "1ae735149fd9264968d166220ca8452802f36e1a3280eea69da8eba5fe6bcddb";
    private static final ResourceLocation HOLD = ResourceLocation.fromNamespaceAndPath("battlerange","hold");
    private BiConsumer<Entity,JsonObject> emit;
    private Cast active;

    public WorldRange(IEventBus bus) {
        String session=System.getProperty("gamebridge.session","");
        if (!session.matches("[0-9a-f]{32}")) return;
        try {
            var config=JsonParser.parseString(Files.readString(Path.of("instance.json"))).getAsJsonObject();
            if (!config.get("extended").getAsBoolean() || !config.get("session").getAsString().equals(session)
                || !config.get("profile").getAsString().equals("minimal")
                || !config.getAsJsonObject("worldSettings").get("preset").getAsString().equals("benchmark")) return;
        } catch (Exception e) { return; }
        bus.addListener(this::connect);
        NeoForge.EVENT_BUS.addListener(EventPriority.HIGHEST,this::tick);
    }

    private static void require(boolean condition,String why) {
        if (!condition) throw new IllegalStateException(why);
    }
    private static JsonObject obj(Object... data) {
        var out=new JsonObject();
        for (int i=0;i<data.length;i+=2) out.add((String)data[i],JSON.toJsonTree(data[i+1]));
        return out;
    }
    private static double[] xyz(Vec3 p) {return new double[]{p.x,p.y,p.z};}
    private static int[] xyz(BlockPos p) {return new int[]{p.getX(),p.getY(),p.getZ()};}

    private void connect(InterModEnqueueEvent e) {
        Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>> provider =
            listener -> { emit=listener; return this::command; };
        InterModComms.sendTo("gamebridge","lab.v1",()->provider);
    }

    private JsonObject command(Entity target, JsonObject args) {
        var server=target.getServer();
        require(target instanceof ServerPlayer && server!=null && !server.isDedicatedServer()
                && !server.isPublished() && server.tickRateManager().isFrozen()
                && server.getWorldData().getLevelName().startsWith("GB_"),"Expected private frozen GameBridge server");
        var p=(ServerPlayer)target;
        require(server.isSingleplayerOwner(p.getGameProfile()) && p.level()==server.overworld()
                && p.serverLevel().getSeed()==771L,"Expected observer and seed 771");
        String action=args.get("action").getAsString();
        if ("arm".equals(action)) {
            require(active==null,"Already armed");
            active=new Cast(p,args);
            active.advance();
        }
        var cast=active;
        require(cast!=null && p==cast.p && cast.id.equals(args.get("cast").getAsString()),"Wrong cast");
        if ("stop".equals(action)) {
            cast.sheep.discard();
            p.getAttribute(Attributes.KNOCKBACK_RESISTANCE).removeModifier(HOLD);
            active=null;
        } else require("arm".equals(action)||"status".equals(action),"Unknown operation");
        return obj("actor",cast.sheep.getStringUUID(),"cast",cast.id,"dimension",cast.level.dimension().location().toString(),
                   "target",p.getStringUUID(),"startGameTime",cast.start,"samples",cast.n,"error",cast.error);
    }

    private void tick(ServerTickEvent.Post event) {
        if (active!=null && active.level.getServer()==event.getServer()) active.advance();
    }

    private final class Cast {
        final ServerPlayer p;
        final ServerLevel level;
        final Sheep sheep;
        final String scene,id;
        final long start;
        StructureTemplate patch;
        int n;
        String error;
        boolean used;
        Vec3 from, aim, direction;

        Cast(ServerPlayer player,JsonObject args) {
            p=player;
            level=p.serverLevel();
            scene=args.get("scene").getAsString();
            id=args.get("cast").getAsString();
            require(List.of("T1","T2","T3","T4","T5-before","T5-after").contains(scene)
                    && id.matches("[a-z0-9_-]{1,48}"),"Unexpected case");
            require(p.gameMode.getGameModeForPlayer()==GameType.SURVIVAL && p.getHealth()>=18
                    && p.position().distanceTo(BASE.add(0,0,20))<0.001,"Expected healthy observer on player anchor");
            for (int x=7;x<=8;x++) for (int z=-11;z<=-6;z++)
                require(level.getChunkSource().getChunkNow(x,z)!=null,"Missing arena chunks");
            require(level.getBlockState(BlockPos.containing(BASE).below()).is(Blocks.STONE),"Missing arena floor");
            require(slots()==(scene.equals("T3")?4095:0),"Incorrect initial cover");
            if ("T4".equals(scene)) {
                try {
                    byte[] bytes=Base64.getDecoder().decode(args.get("insert").getAsString());
                    require(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes)).equals(PATCH),
                            "Use the original 3x4 BlockStudio insert patch");
                    patch=level.getStructureManager().readStructure(NbtIo.readCompressed(
                            new ByteArrayInputStream(bytes),NbtAccounter.create(1024*1024)));
                } catch (Exception ex) {throw new IllegalArgumentException("Invalid insert.nbt",ex);}
            }
            sheep=EntityType.SHEEP.create(level);
            sheep.moveTo(BASE.x,BASE.y,BASE.z,0,0);
            sheep.setNoAi(true);
            sheep.setPersistenceRequired();
            sheep.setYBodyRot(0);
            sheep.setYHeadRot(0);
            require(level.addFreshEntity(sheep),"Failed to create test emitter");
            p.getAttribute(Attributes.KNOCKBACK_RESISTANCE).addTransientModifier(
                    new AttributeModifier(HOLD,1,AttributeModifier.Operation.ADD_VALUE));
            start=level.getGameTime();
        }

        int slots() {
            int mask=0;
            for (int j=0;j<12;j++) {
                var state=level.getBlockState(SLOT.offset(j%3,j/3,0));
                if (state.is(Blocks.STONE)) mask|=1<<j;
                else require(state.isAir(),"Unexpected wall material");
            }
            return mask;
        }

        void advance() {
            if (n>151 || error!=null || level.getGameTime()<start+n) return;
            try {
                require(level.getGameTime()==start+n && !level.getServer().isPublished()
                        && level==p.level() && p.isAlive() && sheep.isAlive()
                        && p.gameMode.getGameModeForPlayer()==GameType.SURVIVAL,"Clock, world or actor changed");
                sample(n);
                n++;
            } catch (RuntimeException ex) {error=ex.toString();}
        }

        void record(String key,int t,JsonObject data) {
            data.addProperty("event","battlerange."+key);
            data.addProperty("scene",scene);
            data.addProperty("cast",id);
            data.addProperty("skillTick",t);
            data.addProperty("targetUuid",p.getStringUUID());
            emit.accept(sheep,data);
        }

        void lock() {
            Vec3 forward=Vec3.directionFromRotation(0,sheep.getYRot()).normalize();
            from=sheep.position().add(forward.scale(3.14)).add(0,3.52,0);
            double dist=Math.max(8,sheep.position().subtract(p.position()).horizontalDistance());
            aim=sheep.position().add(forward.scale(dist));
            aim=new Vec3(aim.x,p.getY()+1.02,aim.z);
            double slope=(aim.y-from.y)/Math.max(6.5,aim.subtract(from).horizontalDistance());
            direction=forward.add(0,Math.max(-.38,Math.min(.34,slope)),0).normalize();
        }

        JsonObject ray() {
            var hit=level.clip(new ClipContext(from,from.add(direction.scale(65)),ClipContext.Block.COLLIDER,
                                               ClipContext.Fluid.NONE,sheep));
            var end=hit.getLocation();
            var box=p.getBoundingBox();
            boolean clear=level.clip(new ClipContext(from,box.getCenter(),ClipContext.Block.COLLIDER,
                                     ClipContext.Fluid.NONE,sheep)).getType()==HitResult.Type.MISS;
            boolean blocked=hit.getType()==HitResult.Type.BLOCK;
            var expanded=box.inflate(.84);
            boolean contact=expanded.contains(from) || expanded.clip(from,end).isPresent();
            return obj("origin",xyz(from),"aim",xyz(aim),"direction",xyz(direction),"endpoint",xyz(end),
                       "blocked",blocked,"block",blocked?xyz(hit.getBlockPos()):null,
                       "distance",from.distanceTo(end),"beforeAim",blocked && from.distanceTo(end)<from.distanceTo(aim),
                       "state",blocked?level.getBlockState(hit.getBlockPos()).getBlock().getDescriptionId():null,
                       "clear",clear,"contact",contact);
        }

        void sample(int t) {
            boolean exit=scene.equals("T2") && t==14 || scene.startsWith("T5-") && t==97;
            boolean back=scene.equals("T5-before") && t==108 || scene.equals("T5-after") && t==110;
            if (exit || back) {
                var a=BASE.add(exit?4:0,0,20);
                p.connection.teleport(a.x,a.y,a.z,p.getYRot(),p.getXRot());
                p.setDeltaMovement(Vec3.ZERO);
                record("move",t,obj("requested",xyz(a),"actual",xyz(p.position())));
            }
            if (t==13) lock();
            if (scene.equals("T4") && t==85) {
                record("before_insert",t,obj("slots",slots(),"ray",ray()));
                require(slots()==0 && patch.placeInWorld(level,SLOT,SLOT,
                        new StructurePlaceSettings().setKnownShape(true).setIgnoreEntities(true),
                        level.random,Block.UPDATE_CLIENTS),"Insert failed");
                record("after_insert",t,obj("slots",slots(),"ray",ray()));
            }
            if (t==109) used=false;
            var r=from==null?null:ray();
            boolean active=t>=96 && t<119;
            boolean eligible=active && !used;
            boolean attempt=eligible && r.get("clear").getAsBoolean() && r.get("contact").getAsBoolean();
            float hp=p.getHealth();
            int cooldown=p.invulnerableTime;
            Boolean accepted=null;
            if (attempt) {
                require(hp>2,"Unsafe health");
                used=true;
                record("attempt",t,obj("hp",hp,"amount",2));
                accepted=p.hurt(level.damageSources().mobAttack(sheep),2f);
                record("outcome",t,obj("hp",p.getHealth(),"accepted",accepted));
            }
            var box=p.getBoundingBox();
            var phase=t<13?"unlocked":t<74?"locked":t<96?"warning":active?"active":t<127?"fade":"off";
            record("sample",t,obj("phase",phase,"slots",slots(),"ray",r,"eligible",eligible,"attempt",attempt,
                    "accepted",accepted,"hpBefore",hp,"hpAfter",p.getHealth(),"invulnerableTicks",cooldown,
                    "feet",xyz(p.position()),"eye",xyz(p.getEyePosition()),"actorFeet",xyz(sheep.position()),
                    "yaw",sheep.getYRot(),"box",new double[]{box.minX,box.minY,box.minZ,box.maxX,box.maxY,box.maxZ},
                    "dayTime",level.getDayTime()%24000,"rain",level.isRaining(),"thunder",level.isThundering()));
        }
    }
}
