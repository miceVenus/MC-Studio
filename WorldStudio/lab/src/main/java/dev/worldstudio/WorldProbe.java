package dev.worldstudio;

import com.google.gson.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.function.*;
import java.util.zip.GZIPOutputStream;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.*;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.*;
import net.minecraft.server.level.*;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.level.*;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.levelgen.structure.BoundingBox;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.InterModComms;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;

/** Server-thread readback for dedicated disposable GameBridge sessions. One full chunk per call. */
@Mod("worldprobe")
public final class WorldProbe {
    private static final Gson G=new Gson();
    public WorldProbe(IEventBus bus){
        String session=System.getProperty("gamebridge.session","");
        if(!session.matches("[a-f0-9]{32}")||!Files.isDirectory(Path.of(".bridge",session)))return;
        bus.addListener((InterModEnqueueEvent e)->{
            Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>> fn=callback->WorldProbe::request;
            InterModComms.sendTo("gamebridge","lab.v1",()->fn);
        });
    }
    private static int[] box(BoundingBox b){
        return new int[]{b.minX(),b.minY(),b.minZ(),b.maxX(),b.maxY(),b.maxZ()};
    }
    private static final class Table {
        final Map<BlockState,Integer> keys=new LinkedHashMap<>();
        int code(BlockState s){return keys.computeIfAbsent(s,v->keys.size());}
        List<Object> entries(){
            List<Object> out=new ArrayList<>();
            for(BlockState s:keys.keySet()){
                var fluid=s.getFluidState();
                out.add(List.of(BlockStateParser.serialize(s),s.isAir(),s.blocksMotion(),
                     fluid.isEmpty()?"":net.minecraft.core.registries.BuiltInRegistries.FLUID.getKey(fluid.getType()).toString()));
            }
            return out;
        }
    }
    private static int[] runs(int min,int max,Table t,IntFunction<BlockState> read){
        int[] row=new int[2*(max-min)];
        int n=0;
        for(int y=min;y<max;y++){
            int code=t.code(read.apply(y));
            if(n==0||row[n-1]!=code){row[n+1]=code;n+=2;}
            row[n-2]=y;
        }
        return Arrays.copyOf(row,n);
    }
    private static String encode(Object obj){
        var bytes=new ByteArrayOutputStream();
        try(var gz=new GZIPOutputStream(bytes)){
            gz.write(G.toJson(obj).getBytes(StandardCharsets.UTF_8));
        }catch(IOException e){throw new UncheckedIOException(e);}
        return Base64.getEncoder().encodeToString(bytes.toByteArray());
    }
    private static JsonObject request(Entity subject,JsonObject args){
        var server=((ServerPlayer)subject).getServer();
        if(server==null||!server.isSameThread()||!server.isSingleplayer())throw new IllegalStateException("Integrated server only");
        ResourceLocation name=ResourceLocation.parse(args.get("dimension").getAsString());
        ServerLevel w=server.getLevel(ResourceKey.create(Registries.DIMENSION,name));
        if(w==null||w.getSeed()!=Long.parseLong(args.get("seed").getAsString()))throw new IllegalArgumentException("Wrong seed or dimension");
        var src=w.getChunkSource();
        var gen=src.getGenerator();
        var result=new JsonObject();
        result.addProperty("dimension",name.toString());
        result.addProperty("seed",Long.toString(w.getSeed()));
        result.addProperty("structuresEnabled",server.getWorldData().worldGenOptions().generateStructures());
        result.addProperty("generator",gen.getClass().getName());
        result.addProperty("minY",w.getMinBuildHeight());
        result.addProperty("maxY",w.getMaxBuildHeight()-1);
        result.addProperty("gameTime",w.getGameTime());
        switch(args.get("action").getAsString()){
            case "meta" -> {return result;}
            case "arena" -> {
                if (!server.tickRateManager().isFrozen())
                    throw new IllegalStateException("Freeze the experiment before sampling the arena");
                var sample = new ArenaRays(w.getMinBuildHeight(),w.getHeight(),pos -> {
                    var loaded = src.getChunkNow(pos.getX() >> 4, pos.getZ() >> 4);
                    return loaded == null ? null : loaded.getBlockState(pos);
                });
                result.addProperty("dayTime",Math.floorMod(w.getDayTime(),24000L));
                result.addProperty("weather",w.isThundering() ? "thunder" : w.isRaining() ? "rain" : "clear");
                result.add("rays",sample.sample(args.getAsJsonObject("rays")));
                return result;
            }
            case "chunk" -> {}
            default -> throw new IllegalArgumentException("Unknown readback action");
        }
        int cx=args.get("cx").getAsInt(),cz=args.get("cz").getAsInt();
        if(Math.abs((long)cx)>1874998||Math.abs((long)cz)>1874998)throw new IllegalArgumentException("Outside world");
        result.addProperty("cx",cx);result.addProperty("cz",cz);
        boolean generate=args.has("generate")&&args.get("generate").getAsBoolean();
        long then=System.nanoTime();
        var chunk=generate?w.getChunk(cx,cz):src.getChunkNow(cx,cz);
        result.addProperty("fetchNanos",System.nanoTime()-then);
        if(chunk==null){result.addProperty("missing",true);return result;}
        var types=w.registryAccess().registryOrThrow(Registries.STRUCTURE);
        var starts=new ArrayList<Object>();
        chunk.getAllStarts().forEach((type,start)->{
            if(start.isValid())starts.add(Map.of("id",String.valueOf(types.getKey(type)),
                "box",box(start.getBoundingBox()),"pieces",start.getPieces().stream().map(p->box(p.getBoundingBox())).toList()));
        });
        var references=new ArrayList<Object>();
        chunk.getAllReferences().forEach((type,items)->{
            for(long ref:items)references.add(List.of(String.valueOf(types.getKey(type)),ChunkPos.getX(ref),ChunkPos.getZ(ref)));
        });
        var blocks=new Table();
        var post=new ArrayList<int[]>();
        var base=new ArrayList<int[]>();
        var biomes=new ArrayList<String>();
        var cursor=new BlockPos.MutableBlockPos();
        int min=w.getMinBuildHeight(),max=w.getMaxBuildHeight();
        int noiseY=Math.clamp(64,min,max-1);
        for(int i=0;i<256;i++){
            int x=16*cx+i%16,z=16*cz+i/16;
            post.add(runs(min,max,blocks,y->chunk.getBlockState(cursor.set(x,y,z))));
            biomes.add(chunk.getNoiseBiome(x>>2,noiseY>>2,z>>2).unwrapKey().orElseThrow().location().toString());
            if(args.has("base")&&args.get("base").getAsBoolean()){
                var col=gen.getBaseColumn(x,z,w,src.randomState());
                base.add(runs(min,max,blocks,col::getBlock));
            }
        }
        result.addProperty("tile",encode(Map.of("palette",blocks.entries(),"columns",post,"base",base,
            "biomes",biomes,"biomeY",noiseY,"starts",starts,"references",references)));
        return result;
    }
}
