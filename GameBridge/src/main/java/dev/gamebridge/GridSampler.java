package dev.gamebridge;

import com.google.gson.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import net.minecraft.core.*;
import net.minecraft.core.registries.*;
import net.minecraft.nbt.*;
import net.minecraft.resources.*;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructureTemplate;
import static dev.gamebridge.Jsons.*;

/** One bounded sampler per private lab. No ticket, generation or chunk load in loaded mode. */
final class GridSampler {
    private final Lab lab;
    private Job active;
    private final LinkedHashMap<String,JsonObject> history=new LinkedHashMap<>();
    GridSampler(Lab lab) {this.lab=lab;}
    static JsonObject capabilities() {
        return obj("installed",true,"version",1,"spaces",List.of("world"),
            "actions",List.of("start","status","cancel","capture"),"policies",List.of("loaded","generate"),
            "limits",obj("size",List.of(4,512),"step",List.of(1,4096),"batch",256,"active",1,
                "captureBlocks",65536,"generatedChunks",256,"grid","studio-grid/1"));
    }
    static ServerLevel dimension(Lab lab,JsonObject args) {
        var id=ResourceLocation.parse(str(args,"dimension"));
        var level=lab.level.getServer().getLevel(ResourceKey.create(Registries.DIMENSION,id));
        check(level!=null,"Unknown dimension "+id+". Select an installed dimension.");
        var seed=Long.toString(level.getSeed());
        if (args.has("seed") || args.has("expectedSeed")) {
            var requested=str(args,args.has("seed")?"seed":"expectedSeed");
            check(seed.equals(requested),"Dimension "+id+" expected seed "+requested+", actual "+seed+". Select matching world.");
        }
        return level;
    }
    JsonObject command(JsonObject args) throws Exception {
        String op=str(args,"action");
        if (op.equals("start")) {
            check(active==null,"Another grid job is active");
            active=new Job(args,dimension(lab,args));
            return active.status();
        }
        if (op.equals("capture")) return capture(args,dimension(lab,args));
        if (!args.has("jobId") && op.equals("status")) return active==null ? obj("state","idle","active",0):active.status();
        String id=label(args,"jobId");
        if (active!=null && active.id.equals(id)) {
            if (op.equals("cancel")) stop("cancelled by caller");
            else {check(op.equals("status"),"Unknown grid action");return active.status();}
        }
        check(history.containsKey(id),"Unknown grid job "+id+" in this session");
        return history.get(id);
    }
    void stop(String reason) {
        if(active!=null) finish("cancelled",reason);
    }
    void pump() {
        if (active==null) return;
        try {
            active.batch();
            if (active.cursor==active.total) finish(active.missing==0?"complete":"incomplete",null);
        } catch(Exception ex) {finish("failed",ex.toString());}
    }
    private void finish(String state,String reason) {
        var job=active;
        active=null;
        try {job.finish(state,reason);}
        catch(Exception ex) {
            job.error=ex.toString();job.state="failed";job.index.clear();
            try {job.writer.close();Files.deleteIfExists(job.partial);} catch(IOException ignored){}
        }
        history.put(job.id,job.status());
        if (history.size()>64) history.remove(history.keySet().iterator().next());
    }

    private JsonObject capture(JsonObject args,ServerLevel level) throws Exception {
        var p=CheckedTemplate.vector(args,"origin",30000000);
        var s=CheckedTemplate.vector(args,"size",128);
        var end=p.offset(s).offset(-1,-1,-1);
        check(s.getX()>0 && s.getY()>0 && s.getZ()>0 && s.getX()*s.getY()*s.getZ()<=65536,"Invalid capture size");
        check(level.getWorldBorder().isWithinBounds(p) && level.getWorldBorder().isWithinBounds(end)
              && p.getY()>=level.getMinBuildHeight() && end.getY()<level.getMaxBuildHeight(),"Capture outside world");
        for(int z=p.getZ()>>4;z<=(end.getZ()>>4);z++) for(int x=p.getX()>>4;x<=(end.getX()>>4);x++)
            check(level.getChunkSource().getChunkNow(x,z)!=null,"Capture needs available chunk "+x+","+z+". Request a smaller region.");
        var template=new StructureTemplate();
        template.fillFromWorld(level,p,s,false,null);
        var name="detail"+UUID.randomUUID().toString().replace("-","")+".nbt";
        var file=lab.bridge.io.resolve(name);
        NbtIo.writeCompressed(template.save(new CompoundTag()),file);
        return obj("file",name,"sha256",CheckedTemplate.digest(Files.readAllBytes(file)),
                   "dimension",level.dimension().location().toString(),"seed",Long.toString(level.getSeed()),
                   "origin",CheckedTemplate.point(p),"size",CheckedTemplate.point(s),"space","world",
                   "entities","ignored","blockStates",true,"context",lab.context());
    }

    private final class Job {
        final String id="grid"+UUID.randomUUID().toString().replace("-","");
        final ServerLevel level;
        final String dimension,seed,policy;
        final int x0,z0,size,step,noiseY,minY,maxY,budget,total;
        final long started;
        final Path folder,partial;
        final MessageDigest digest;
        final BufferedWriter writer;
        final Map<String,Integer> biomes=new LinkedHashMap<>();
        final Map<Block,Integer> blocks=new LinkedHashMap<>();
        final int[] biome;
        final LinkedHashMap<String,String> index=new LinkedHashMap<>();
        final JsonArray gaps=new JsonArray();
        int cursor,missing,values,generated;
        int gapStart=-1;
        String state="running",error;
        final Set<Long> requested=new HashSet<>();

        Job(JsonObject a,ServerLevel level) throws Exception {
            this.level=level;
            started=level.getGameTime();
            dimension=level.dimension().location().toString();
            seed=Long.toString(level.getSeed());
            minY=level.getMinBuildHeight();maxY=level.getMaxBuildHeight();
            x0=integer(a,"x0",-29999984,29999984,0);z0=integer(a,"z0",-29999984,29999984,0);
            size=integer(a,"size",4,512,16);total=size*size;
            step=integer(a,"step",1,4096,1);
            noiseY=integer(a,"noiseY",minY,maxY-1,Math.clamp(level.getSeaLevel(),minY,maxY-1));
            budget=integer(a,"batch",1,256,64);
            policy=opt(a,"policy","loaded");
            check(policy.equals("loaded") || policy.equals("generate"),"Expected policy loaded or generate");
            if (policy.equals("generate")) {
                check("minimal".equals(str(lab.bridge.config,"profile")),"Generation is only available in test worlds");
                long columns=Math.min(size,((x0+(size-1)*step)>>4)-(x0>>4)+1);
                long rows=Math.min(size,((z0+(size-1)*step)>>4)-(z0>>4)+1);
                check(columns*rows<=256,"Split generation requests into regions covering at most 256 chunks");
            }
            check(level.getWorldBorder().isWithinBounds(new BlockPos(x0,noiseY,z0)) &&
                  level.getWorldBorder().isWithinBounds(new BlockPos(x0+(size-1)*step,noiseY,z0+(size-1)*step)),
                  "Grid outside world bounds");
            biome=new int[total];
            folder=Files.createDirectory(lab.bridge.io.resolve(id));
            partial=folder.resolve("grid.part");
            digest=MessageDigest.getInstance("SHA-256");
            writer=new BufferedWriter(new OutputStreamWriter(new DigestOutputStream(
                    Files.newOutputStream(partial,StandardOpenOption.CREATE_NEW),digest),StandardCharsets.UTF_8));
            writer.write("{\"columns\":[");
        }
        private void closeGap() {
            if (gapStart<0) return;
            gaps.add(obj("first",gapStart,"count",cursor-gapStart,"reason","chunk_unavailable"));
            gapStart=-1;
        }
        void batch() throws IOException {
            long start=System.nanoTime();
            boolean loaded=false;
            var p=new BlockPos.MutableBlockPos();
            for (int n=0;n<budget && cursor<total;n++) {
                if (n>0 && System.nanoTime()-start>6_000_000L) break;
                int x=x0+(cursor%size)*step,z=z0+(cursor/size)*step;
                var chunk=level.getChunkSource().getChunkNow(x>>4,z>>4);
                if (chunk==null && policy.equals("generate")) {
                    if (loaded) break;
                    loaded=true;
                    long key=net.minecraft.world.level.ChunkPos.asLong(x>>4,z>>4);
                    if (requested.add(key)) generated++;
                    chunk=level.getChunk(x>>4,z>>4);
                }
                if (chunk==null) {
                    if (gapStart<0) gapStart=cursor;
                    missing++;cursor++;continue;
                }
                closeGap();
                var b=chunk.getNoiseBiome(x>>2,noiseY>>2,z>>2).unwrapKey().orElseThrow().location().toString();
                biome[cursor]=biomes.computeIfAbsent(b,k->biomes.size());
                int last=-1;
                var col=new StringBuilder("[");
                for(int y=minY;y<maxY;y++) {
                    Block block=chunk.getBlockState(p.set(x,y,z)).getBlock();
                    int next=blocks.computeIfAbsent(block,k->blocks.size());
                    if (last!=next) {
                        if (last!=-1) col.append(y-1).append(',').append(last).append(',');
                        last=next;
                        values+=2;
                    }
                }
                check(values<=6400000 && blocks.size()<=4096 && biomes.size()<=4096,
                      "Sample exceeds studio-grid/1 limits. Split it into smaller tiles.");
                if (cursor>missing) writer.write(',');
                writer.write(col.append(maxY-1).append(',').append(last).append(']').toString());
                cursor++;
            }
        }
        JsonObject bounds() {
            return obj("dimension",dimension,"seed",seed,"x0",x0,"z0",z0,"size",size,"step",step,
                       "noiseY",noiseY,"minY",minY,"maxY",maxY,"sea",level.getSeaLevel());
        }
        void finish(String state,String reason) throws Exception {
            this.state=state;error=reason;
            closeGap();
            boolean complete=state.equals("complete") && cursor==total && missing==0;
            var deps=new JsonArray();
            try (writer) {
                if (complete) {
                    var fields=bounds();
                    fields.addProperty("format","studio-grid/1");
                    fields.addProperty("source","external");
                    fields.add("noise",new JsonObject());
                    fields.add("biome",GSON.toJsonTree(biome));
                    fields.add("biomes",GSON.toJsonTree(biomes.keySet()));
                    fields.add("blocks",GSON.toJsonTree(blocks.keySet().stream().map(b->BuiltInRegistries.BLOCK.getKey(b).toString()).toList()));
                    writer.write("],"+GSON.toJson(fields).substring(1));
                }
            }
            if (complete) {
                var sha=HexFormat.of().formatHex(digest.digest());
                Files.move(partial,folder.resolve("grid.json"),StandardCopyOption.ATOMIC_MOVE);
                index.put("grid.json",sha);
                deps.add(obj("id","gamebridge:grid/"+id,"revision",sha,"path","grid.json","sha256",sha));
            } else Files.deleteIfExists(partial);
            var source=bounds();
            source.addProperty("format","web-grid-source/1");
            source.addProperty("id","gamebridge:sample/"+id);
            source.add("dependencies",deps);
            source.addProperty("jobId",id);
            source.addProperty("state",state);
            source.addProperty("source","external");
            source.addProperty("samplingVersion",1);
            source.addProperty("policy",policy);
            source.addProperty("complete",complete);
            source.addProperty("columns",cursor-missing);
            source.addProperty("missingColumns",missing);
            source.addProperty("remaining",total-cursor);
            source.addProperty("batch",budget);
            source.addProperty("blockStates",false);
            source.addProperty("biomeSampling","raw quart biome at noiseY");
            source.addProperty("order","x-fast");
            source.addProperty("startGameTime",started);
            source.addProperty("endGameTime",level.getGameTime());
            source.addProperty("profile",str(lab.bridge.config,"profile"));
            source.addProperty("world",lab.bridge.world);
            source.addProperty("session",str(lab.bridge.config,"session"));
            source.add("mods",lab.bridge.config.get("mods"));
            source.addProperty("minecraft",opt(lab.bridge.config,"minecraft","1.21.1"));
            source.addProperty("loader",opt(lab.bridge.config,"loader","neoforge-21.1.268"));
            source.addProperty("requestedChunks",generated);
            source.add("missing",gaps);
            if (error!=null) source.addProperty("error",error);
            if (complete) source.addProperty("gridSha256",index.get("grid.json"));
            source.addProperty("revision",CheckedTemplate.digest(GSON.toJson(source).getBytes(StandardCharsets.UTF_8)));
            var file=folder.resolve("source.json");
            write(file,source);
            index.put("source.json",CheckedTemplate.digest(Files.readAllBytes(file)));
        }
        JsonObject status() {
            var info=bounds();
            info.addProperty("jobId",id);
            info.addProperty("state",state);
            info.addProperty("policy",policy);
            info.addProperty("processed",cursor);
            info.addProperty("total",total);
            info.addProperty("progress",cursor/(double)total);
            info.addProperty("missingColumns",missing);
            info.addProperty("cancelable",state.equals("running"));
            info.addProperty("requestedChunks",generated);
            info.add("output",GSON.toJsonTree(index));
            info.addProperty("folder",id);
            if (error!=null) info.addProperty("error",error);
            return info;
        }
    }
}
