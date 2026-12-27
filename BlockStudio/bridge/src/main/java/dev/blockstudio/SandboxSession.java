package dev.blockstudio;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.logging.LogUtils;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.gametest.framework.GameTestServer;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.NbtUtils;
import net.minecraft.nbt.Tag;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.LightLayer;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.tick.ServerTickEvent;

/**
 * A local, opt-in file mailbox. It cannot be enabled by a world, datapack, command or network message.
 * Server changes run on the owning tick thread. No command strings or arbitrary file paths are accepted.
 */
final class SandboxSession {
    private static final Gson JSON = new Gson();
    static final String LEVEL = "BlockStudio_Sandbox";
    static final Path DIR = Path.of(System.getProperty("blockstudio.live", "")).toAbsolutePath().normalize();
    private static final int FLAGS = Block.UPDATE_CLIENTS | Block.UPDATE_KNOWN_SHAPE | Block.UPDATE_SUPPRESS_DROPS;
    private static final int BUDGET = 1024;
    private static volatile boolean stopped;
    private static boolean started;
    private static boolean integrated;
    private static long deadline;
    private static long nextTick;
    private static String active;
    private static int delay;
    private static boolean needsImage;
    static volatile String screenshot;
    static volatile String captureError;
    private static final Map<BlockPos,Saved> original = new HashMap<>();
    private static final List<Write> pending = new ArrayList<>();
    private static int cursor;

    private record Saved(BlockState state, CompoundTag nbt) {}
    private record Write(BlockPos at, Saved desired, boolean restore) {}

    static boolean enabled() { return !System.getProperty("blockstudio.live", "").isBlank(); }
    static boolean finished() { return stopped; }
    static void register() { NeoForge.EVENT_BUS.addListener(SandboxSession::tick); }

    private static void publish(String file, Object body) throws IOException {
        var temp = Files.createTempFile(DIR,"response-",".tmp");
        Files.writeString(temp, JSON.toJson(body));
        Files.move(temp,DIR.resolve(file),StandardCopyOption.REPLACE_EXISTING);
    }

    private static void reply(Map<String,?> payload) throws IOException {
        var body = new TreeMap<String,Object>(payload);
        body.put("id",active);
        if (!body.containsKey("ok")) body.put("ok",true);
        publish(active+".reply.json",body);
        active = null;
        delay = 0;
        needsImage = false;
        cursor=0;
        pending.clear();
        deadline=System.nanoTime()+1_800_000_000_000L;
    }

    private static boolean authorized(MinecraftServer server) {
        return server instanceof GameTestServer || (server.isSingleplayer() && !server.isPublished()
            && LEVEL.equals(server.getWorldData().getLevelName()));
    }

    private static void tick(ServerTickEvent.Post event) {
        var server=event.getServer();
        if (stopped || !authorized(server)) return;
        // GameTestServer normally fast-forwards thousands of ticks a second. Match the
        // game's real tick period for this opt-in, externally controlled session only.
        if (server instanceof GameTestServer) {
            long wait=nextTick-System.nanoTime();
            if (wait>0) java.util.concurrent.locks.LockSupport.parkNanos(wait);
            nextTick=System.nanoTime()+50_000_000L;
        }
        var level=server.overworld();
        if (level==null) return;
        try {
            if (!started) {
                integrated=!(server instanceof GameTestServer);
                if (integrated && server.getPlayerList().getPlayers().isEmpty()) return;
                Files.createDirectories(DIR);
                publish("ready.json",Map.of("format","blockstudio.live/1","client",integrated,
                        "game",SharedConstants.getCurrentVersion().getName(),"world",server.getWorldData().getLevelName(),
                        "pid",ProcessHandle.current().pid()));
                deadline=System.nanoTime()+1_800_000_000_000L;
                started=true;
            }
            if (System.nanoTime()>deadline) {
                stopped=true;
                publish("stopped.json",Map.of("reason","idle"));
                return;
            }
            if (active!=null) {
                if (delay-->0) return;
                if (needsImage) {
                    screenshot=active;
                    needsImage=false;
                    return;
                }
                if (screenshot!=null) return;
                if (captureError!=null) {
                    String message=captureError;
                    captureError=null;
                    throw new IOException(message);
                }
                if (!pending.isEmpty()) {
                    writeBatch(level);
                } else if (Files.isRegularFile(DIR.resolve(active+".png"))) {
                    reply(Map.of("image",active+".png"));
                } else {
                    reply(Map.of("tick",level.getGameTime()));
                }
                return;
            }
            Path input=DIR.resolve("request.json");
            if (!Files.isRegularFile(input,LinkOption.NOFOLLOW_LINKS)) return;
            if (Files.size(input)>4_194_304L) throw new IOException("Mailbox request too large");
            var req=JsonParser.parseString(Files.readString(input)).getAsJsonObject();
            Files.delete(input);
            String id=req.get("id").getAsString();
            if (!id.matches("[0-9a-f]{32}")) throw new IOException("Invalid request id");
            active=id;
            switch(req.get("action").getAsString()) {
                case "place" -> prepare(level,req);
                case "read" -> read(level,req);
                case "camera" -> camera(level,req);
                case "screenshot" -> {
                    if (!integrated) throw new IOException("Screen capture needs a client session");
                    delay=bounded(req,"delay",0,1200);
                    needsImage=true;
                }
                case "advance" -> delay=bounded(req,"ticks",1,1200)-1;
                case "status" -> reply(Map.of("tick",level.getGameTime(),"touched",original.size(),"client",integrated));
                case "stop" -> {
                    reply(Map.of("stopped",true));
                    stopped=true;
                    publish("stopped.json",Map.of("reason","stop"));
                }
                default -> throw new IOException("Unknown sandbox action");
            }
        } catch (Exception ex) {
            LogUtils.getLogger().error("BlockStudio sandbox request failed",ex);
            if (active!=null) try {
                reply(Map.of("ok",false,"error",ex.toString(),"applied",cursor));
            } catch (IOException error) { stopped=true; }
        }
    }

    private static int bounded(JsonObject data,String key,int low,int high) {
        int v=data.get(key).getAsInt();
        if (v<low || v>high) throw new IllegalArgumentException(key+" outside "+low+".."+high);
        return v;
    }

    private static BlockPos point(com.google.gson.JsonArray p) {
        return new BlockPos(p.get(0).getAsInt(),p.get(1).getAsInt(),p.get(2).getAsInt());
    }

    private static BlockPos check(ServerLevel level,BlockPos p) {
        if (!level.isInWorldBounds(p) || Math.abs((long)p.getX())>2048 || Math.abs((long)p.getZ())>2048)
            throw new IllegalArgumentException("Outside test area at "+p.toShortString());
        return p;
    }

    private static BlockState state(CompoundTag record) {
        var key=ResourceLocation.parse(record.getString("Name"));
        if (!BuiltInRegistries.BLOCK.containsKey(key)) throw new IllegalArgumentException("Missing block "+key);
        var state=NbtUtils.readBlockState(BuiltInRegistries.BLOCK.asLookup(),record);
        var props=record.getCompound("Properties");
        var actual=NbtUtils.writeBlockState(state).getCompound("Properties");
        for (String p:props.getAllKeys())
            if (!props.getString(p).equals(actual.getString(p))) throw new IllegalArgumentException("Bad state "+record);
        return state;
    }

    private static void prepare(ServerLevel level,JsonObject request) throws IOException {
        BlockPos base=point(request.getAsJsonArray("origin"));
        Path source=DIR.resolve(active+".nbt");
        if (!Files.isRegularFile(source,LinkOption.NOFOLLOW_LINKS)) throw new IOException("Missing template");
        var doc=NbtIo.readCompressed(source,NbtAccounter.create(128L<<20));
        if (doc.getInt("DataVersion")!=SharedConstants.getCurrentVersion().getDataVersion().getVersion())
            throw new IllegalArgumentException("Migrate this template before placing it");
        var palette=doc.getList("palette",Tag.TAG_COMPOUND);
        var states=new ArrayList<BlockState>();
        for(int i=0;i<palette.size();i++) states.add(state(palette.getCompound(i)));
        var blocks=doc.getList("blocks",Tag.TAG_COMPOUND);
        var restore=doc.getList("restore",Tag.TAG_LIST);
        if (blocks.size()+restore.size()>500000) throw new IllegalArgumentException("Split this update into regions");
        for (int i=0;i<restore.size();i++) {
            var row=restore.getList(i);
            var at=check(level,base.offset(row.getInt(0),row.getInt(1),row.getInt(2)));
            if (original.containsKey(at)) pending.add(new Write(at,original.get(at),true));
        }
        for (int i=0;i<blocks.size();i++) {
            var entry=blocks.getCompound(i);
            var row=entry.getList("pos",Tag.TAG_INT);
            var at=check(level,base.offset(row.getInt(0),row.getInt(1),row.getInt(2)));
            var value=states.get(entry.getInt("state"));
            var nbt=entry.contains("nbt",Tag.TAG_COMPOUND)?entry.getCompound("nbt"):null;
            if (nbt!=null&&!value.hasBlockEntity()) throw new IllegalArgumentException("Invalid block entity at "+at.toShortString());
            pending.add(new Write(at,new Saved(value,nbt),false));
        }
        writeBatch(level);
    }

    private static Saved snapshot(ServerLevel level,BlockPos at) {
        var be=level.getBlockEntity(at);
        return new Saved(level.getBlockState(at),be==null?null:be.saveWithFullMetadata(level.registryAccess()));
    }

    private static void writeBatch(ServerLevel level) throws IOException {
        int last=Math.min(cursor+BUDGET,pending.size());
        for (;cursor<last;cursor++) {
            var item=pending.get(cursor);
            var at=item.at;
            if (!item.restore) original.computeIfAbsent(at,k->snapshot(level,k));
            var value=item.desired;
            if (level.getBlockEntity(at)!=null) level.removeBlockEntity(at);
            level.setBlock(at,value.state,FLAGS);
            if (value.nbt!=null) {
                var be=level.getBlockEntity(at);
                if (be==null) throw new IOException("Missing block entity at "+at.toShortString());
                var type=BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(be.getType()).toString();
                if (value.nbt.contains("id")&&!type.equals(value.nbt.getString("id")))
                    throw new IOException("Block entity type mismatch at "+at.toShortString());
                be.loadWithComponents(value.nbt,level.registryAccess());
                be.setChanged();
                level.sendBlockUpdated(at,value.state,value.state,Block.UPDATE_CLIENTS);
            }
            if (item.restore) original.remove(at);
        }
        if (cursor==pending.size()) reply(Map.of("applied",cursor,"touched",original.size()));
    }

    private static void read(ServerLevel level,JsonObject request) throws IOException {
        var points=request.getAsJsonArray("points");
        if (points.size()>4096) throw new IllegalArgumentException("Limit queries to 4096 points");
        var cells=new ArrayList<Map<String,Object>>();
        for(var value:points) {
            var p=check(level,point(value.getAsJsonArray()));
            var current=snapshot(level,p);
            var state=current.state;
            var fields=new TreeMap<String,Object>();
            fields.put("world",new int[]{p.getX(),p.getY(),p.getZ()});
            fields.put("id",BuiltInRegistries.BLOCK.getKey(state.getBlock()).toString());
            var tag=NbtUtils.writeBlockState(state).getCompound("Properties");
            var props=new TreeMap<String,String>();
            for(var key:tag.getAllKeys()) props.put(key,tag.getString(key));
            fields.put("properties",props);
            fields.put("light",level.getBrightness(LightLayer.BLOCK,p));
            fields.put("sky",level.getBrightness(LightLayer.SKY,p));
            fields.put("emission",state.getLightEmission(level,p));
            fields.put("collision",state.getCollisionShape(level,p).toAabbs().stream()
                .map(box->new double[]{box.minX,box.minY,box.minZ,box.maxX,box.maxY,box.maxZ}).toList());
            if (current.nbt!=null) {
                var out=new ByteArrayOutputStream();
                NbtIo.writeCompressed(current.nbt,out);
                fields.put("nbt",java.util.Base64.getEncoder().encodeToString(out.toByteArray()));
            }
            cells.add(fields);
        }
        reply(Map.of("cells",cells,"tick",level.getGameTime()));
    }

    private static void camera(ServerLevel level,JsonObject request) throws IOException {
        if (!integrated) throw new IOException("Camera needs a client session");
        var player=level.getServer().getPlayerList().getPlayers().getFirst();
        var eye=request.getAsJsonArray("eye");
        check(level,point(eye));
        player.setGameMode(request.has("creative")&&request.get("creative").getAsBoolean()?GameType.CREATIVE:GameType.SPECTATOR);
        player.getAbilities().flying=true;
        player.onUpdateAbilities();
        float yaw=request.get("yaw").getAsFloat(), pitch=request.get("pitch").getAsFloat();
        player.teleportTo(level,eye.get(0).getAsDouble(),eye.get(1).getAsDouble()-player.getEyeHeight(),
                eye.get(2).getAsDouble(),yaw,pitch);
        if (request.has("time")) level.setDayTime(bounded(request,"time",0,23999));
        reply(Map.of("player",player.getGameProfile().getName(),"eye",eye,"yaw",yaw,"pitch",pitch));
    }
}
