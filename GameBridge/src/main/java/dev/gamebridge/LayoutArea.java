package dev.gamebridge;

import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.Clearable;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.levelgen.structure.templatesystem.*;
import static dev.gamebridge.Jsons.*;
import static dev.gamebridge.CheckedTemplate.*;

/** Opt-in target region in a disposable world. No template entities or player saves. */
final class LayoutArea {
    private final Lab lab;
    private Job active;
    private static final int FLAGS=Block.UPDATE_CLIENTS|Block.UPDATE_KNOWN_SHAPE|Block.UPDATE_SUPPRESS_DROPS;
    private static final int MAX_PARTS=4096, MAX_RECORDS=2_100_000;
    LayoutArea(Lab lab) {this.lab=lab;}
    private static boolean enabled(JsonObject config) {
        return flag(config,"extended",false) && !flag(config,"reopen",false) && "minimal".equals(str(config,"profile"));
    }
    static JsonObject capabilities(JsonObject config) {
        return obj("installed",enabled(config),"version",1,"spaces",List.of("structure","world"),
                "actions",List.of("begin","next","status","retry","reset","inspect","check","fixture"),
                "rangeProbe",1,"materialFixture",1,
                "guarded",true,"maxReviewCells",ReviewBlocks.LIMIT,"maxReviewParts",64,
                "limits",obj("maxParts",MAX_PARTS,"maxRecords",MAX_RECORDS,"entities","ignored",
                "placement","translation","world","disposable","enable","start --extended"));
    }
    JsonObject command(JsonObject args) throws Exception {
        check(enabled(lab.bridge.config),"Layout area unavailable. Start a fresh minimal world with --extended.");
        String action=str(args,"action");
        if ("status".equals(action)) return active==null?obj("state","idle"):active.status();
        check(lab.level.getServer().tickRateManager().isFrozen(),"Freeze the lab before modifying the target area");
        if ("check".equals(action)) return new ReviewBlocks(lab,args,false).compare();
        if ("begin".equals(action)) {
            check(active==null,"A layout is active. Restore that instance before starting another one.");
            active=new Job(args);
            return active.status();
        }
        var job=active;
        check(job!=null && job.id.equals(str(args,"instanceId")),"Unknown layout instance");
        job.checkIdentity(args);
        switch(action) {
            case "next" -> job.advance(integer(args,"batch",1,16,4));
            case "retry" -> {
                check(job.state.equals("failed"),"There is no failed part to retry");
                check(job.guard==null || job.resume.equals("restoring"),"Reset the guarded layout and start a new review");
                job.state=job.resume;
                job.error=null;
                job.advance(integer(args,"batch",1,16,4));
            }
            case "reset" -> {
                check(lab.take==null,"Disarm the take before restoring its layout");
                job.beginRestore();
                job.advance(integer(args,"batch",1,16,4));
            }
            case "fixture" -> {
                var pos=xyz(args,"worldPos",30000000);
                confirmRange(args,Set.of(BlockPos.containing(pos),BlockPos.containing(pos).above()));
                check(lab.take==null && lab.observer.isSpectator()
                        && "benchmark".equals(opt(WorldSetup.config(lab.bridge),"preset","")),
                        "Use an idle benchmark spectator for a layout fixture");
                return lab.spawn(obj("id",label(args,"id"),"type",opt(args,"type","minecraft:sheep"),
                        "ai",false,"livingOnly",true,
                        "yaw",num(args,"yaw",-360,360,0)),pos);
            }
            case "inspect" -> {return job.inspect(vector(args,"pos",30000000));}
            default -> throw new IllegalArgumentException("Unknown layout action");
        }
        if (job.state.equals("restored")) active=null;
        return job.status();
    }
    void confirmRange(JsonObject a,Set<BlockPos> cells) {
        var job=active;
        check(job!=null && job.id.equals(str(a,"instanceId")) && job.state.equals("complete")
                && job.level==lab.level && !job.translated && job.guard==null && job.policy.equals("loaded")
                && job.hash.equals(job.revision),"Expected a complete original layout in loaded chunks");
        job.checkIdentity(a);
        if(!cells.isEmpty()){
            var remaining=new HashSet<>(cells);
            for(var part:job.backups)for(var saved:part)remaining.remove(saved.position);
            check(remaining.isEmpty(),"Position outside backed-up layout footprint");
            for(var p:cells)check(job.level.getChunkSource().getChunkNow(p.getX()>>4,p.getZ()>>4)!=null,
                    "Range chunk not loaded at "+p);
        }
    }
    private record Backup(BlockPos position, BlockState state, CompoundTag nbt) {}
    private record Part(JsonObject spec,BlockPos origin,BlockPos size,Path path) {}
    private final class Job {
        final String id,revision,hash,structureId,policy,markerHash;
        final BlockPos origin,size;
        final ServerLevel level;
        final List<Part> parts=new ArrayList<>();
        final List<List<Backup>> backups=new ArrayList<>();
        final ReviewBlocks guard;
        final List<Map<BlockPos,BlockState>> reviewed=new ArrayList<>();
        final Set<BlockPos> footprint=new HashSet<>();
        JsonArray conflicts;
        final Set<Long> chunks=new HashSet<>();
        final boolean translated;
        final int records;
        int index,verified,processed,placed,restored;
        String state="preflight",resume,error;
        Job(JsonObject a) throws Exception {
            level=GridSampler.dimension(lab,a);
            id=label(a,"instanceId");
            revision=str(a,"revision");
            hash=str(a,"layoutSha256");
            policy=opt(a,"policy","loaded");
            check(policy.equals("loaded") || policy.equals("generate"),"Unknown layout chunk policy");
            var folder=lab.bridge.io.resolve(id);
            check(!Files.isSymbolicLink(folder) && folder.toRealPath().getParent().equals(lab.bridge.io.toRealPath()),"Non-local layout");
            var file=folder.resolve("layout.json");
            check(Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS) && Files.size(file)<16*1024*1024,"Missing or oversized layout");
            var bytes=Files.readAllBytes(file);
            check(digest(bytes).equals(hash),"layout.json SHA-256 mismatch");
            var doc=JsonParser.parseString(new String(bytes,java.nio.charset.StandardCharsets.UTF_8)).getAsJsonObject();
            check("blockstudio.chunks/1".equals(str(doc,"format")),"Unsupported layout version");
            structureId=str(doc,"id");
            markerHash=str(doc,"marker_sha256");
            check(markerHash.equals(str(a,"markerSha256")),"Layout marker digest mismatch");
            var original=vector(doc,"origin",30000000);
            translated=a.has("origin");
            origin=translated?vector(a,"origin",30000000):original;
            size=vector(doc,"size",1024);
            check(size.getX()>0 && size.getY()>0 && size.getZ()>0,"Invalid layout dimensions");
            var max=origin.offset(size).offset(-1,-1,-1);
            check(origin.getY()>=level.getMinBuildHeight() && max.getY()<level.getMaxBuildHeight() &&
                  level.getWorldBorder().isWithinBounds(origin) && level.getWorldBorder().isWithinBounds(max),
                  "Layout outside target dimension at "+origin+".."+max);
            check(!lab.travel.overlaps(level,origin,max),"Layout overlaps a lab arena");
            records=integer(doc,"records",0,MAX_RECORDS,-1);
            check(records>=0,"Missing layout.json.records. Re-export the structure.");
            var list=doc.getAsJsonArray("chunks");
            check(list.size()>0 && list.size()<=MAX_PARTS,"Invalid layout part count");
            guard=a.has("changes")?new ReviewBlocks(lab,a,true):null;
            if(guard!=null){
                check(!translated && policy.equals("loaded") && revision.equals(hash),"Review requires original coordinates, loaded policy and exact layout hash");
                check(list.size()<=64 && records==guard.expected.size(),"Review count mismatch or too many parts");
                check(integer(doc,"entity_count",0,Integer.MAX_VALUE,0)==0,"Review forbids entity records");
            }
            var seen=new HashSet<String>();
            for (int i=0;i<list.size();i++) {
                var piece=list.get(i).getAsJsonObject();
                check(str(piece,"sha256").matches("[a-f0-9]{64}"),"Invalid layout.json.chunks["+i+"].sha256");
                var local=vector(piece,"offset",1024);
                var extent=vector(piece,"size",1024);
                var world=vector(piece,"world",30000000);
                check(original.offset(local).equals(world),"Inconsistent world vs offset on part "+i);
                var start=translated?origin.offset(local):world;
                check(local.getX()>=0 && local.getY()>=0 && local.getZ()>=0 && extent.getX()>0 && extent.getX()<=16 &&
                        extent.getY()>0 && extent.getZ()>0 && extent.getZ()<=16 &&
                        local.getX()+extent.getX()<=size.getX() && local.getY()+extent.getY()<=size.getY() &&
                        local.getZ()+extent.getZ()<=size.getZ(),"Part outside layout at "+start);
                check(seen.add(str(piece,"id")),"Duplicate part "+str(piece,"id"));
                var target=folder.resolve("part-"+i+".nbt");
                parts.add(new Part(piece,start,extent,target));
            }
        }
        void checkIdentity(JsonObject a) {
            check(str(lab.bridge.config,"session").equals(str(a,"session")) && revision.equals(str(a,"revision"))
                  && hash.equals(str(a,"layoutSha256")),"Layout session or revision changed. Reopen the matching test context.");
        }
        JsonObject inspect(BlockPos p) {
            check(p.getX()>=origin.getX() && p.getY()>=origin.getY() && p.getZ()>=origin.getZ() &&
                  p.getX()<origin.getX()+size.getX() && p.getY()<origin.getY()+size.getY() && p.getZ()<origin.getZ()+size.getZ(),
                  "Inspect point outside layout");
            var chunk=level.getChunkSource().getChunkNow(p.getX()>>4,p.getZ()>>4);
            check(chunk!=null,"Requested chunk not loaded");
            var b=chunk.getBlockState(p);
            var be=level.getBlockEntity(p);
            return obj("pos",point(p),"state",b.toString(),"type",net.minecraft.core.registries.BuiltInRegistries.BLOCK.getKey(b.getBlock()).toString(),
                  "blockEntity",be==null?null:be.saveWithFullMetadata(level.registryAccess()).toString());
        }
        void ready(Part part) {
            var lo=part.origin;
            var hi=lo.offset(part.size).offset(-1,-1,-1);
            for (int z=lo.getZ()>>4;z<=hi.getZ()>>4;z++) for (int x=lo.getX()>>4;x<=hi.getX()>>4;x++) {
                var chunk=level.getChunkSource().getChunkNow(x,z);
                if (chunk==null && policy.equals("generate")) chunk=level.getChunk(x,z);
                check(chunk!=null,"Chunk unavailable at ["+x+","+z+"]. Load it or explicitly request generation in a fresh test.");
                chunks.add(net.minecraft.world.level.ChunkPos.asLong(x,z));
            }
        }
        void validate(Part part) throws Exception {
            var checked=CheckedTemplate.read(part.path,level,part.spec,8_388_608,guard!=null);
            check(checked.offsets().size()==integer(part.spec,"blocks",0,MAX_RECORDS,0)+integer(part.spec,"air",0,MAX_RECORDS,0),
                  "Wrong block count for "+str(part.spec,"id"));
            check(processed+checked.offsets().size()<=records,"Layout record count exceeded");
            if (index+1==parts.size())
                check(processed+checked.offsets().size()==records,
                        "Expected "+records+" records, checked "+(processed+checked.offsets().size())+". Re-export the layout.");
            if(guard==null) ready(part);
            else{
                check(!part.spec.has("entities") || part.spec.getAsJsonArray("entities").isEmpty(),
                        "Entity data in review part at "+part.origin);
                var cells=new LinkedHashMap<BlockPos,BlockState>();
                for(var cell:checked.reviewedStates().entrySet()){
                    var p=part.origin.offset(cell.getKey());
                    check(footprint.add(p) && cell.getValue().equals(guard.after.get(p)),
                            "Unexpected, duplicate or incorrect NBT state at "+p);
                    cells.put(p,cell.getValue());
                }
                reviewed.add(cells);
            }
            processed+=checked.offsets().size();
            verified++;
        }
        // A bounded sparse patch uses the exact palette validated above. No file I/O,
        // command boundary or game tick between the final comparison and first write.
        void applyReview(){
            check(lab.level==level && !lab.travel.overlaps(level,origin,origin.offset(size).offset(-1,-1,-1)),
                    "Review dimension or arena changed");
            check(footprint.equals(guard.expected.keySet()),"Incomplete layout footprint");
            conflicts=guard.compare().getAsJsonArray("conflicts");
            check(conflicts.isEmpty(),"Review conflicts before first write");
            for(var part:parts) ready(part);
            for(var cells:reviewed){
                var backup=new ArrayList<Backup>();
                backups.add(backup);
                for(var entry:cells.entrySet()){
                    var p=entry.getKey();
                    var old=level.getBlockState(p);
                    check(old.equals(guard.expected.get(p)),"State changed during apply at "+p);
                    backup.add(new Backup(p,old,null));
                    level.setBlock(p,entry.getValue(),FLAGS);
                    check(level.getBlockState(p).equals(entry.getValue()),"Write did not take effect at "+p);
                }
                placed++;
                index++;
            }
        }
        void place(Part part) throws Exception {
            var checked=CheckedTemplate.read(part.path,level,part.spec,8_388_608);
            ready(part);
            if (backups.size()==index) {
                var backup=new ArrayList<Backup>();
                for (var offset:checked.offsets()) {
                    var p=part.origin.offset(offset);
                    var be=level.getBlockEntity(p);
                    backup.add(new Backup(p,level.getBlockState(p),be==null?null:be.saveWithFullMetadata(level.registryAccess())));
                }
                backups.add(backup);
            } else restore(index);
            if (!checked.offsets().isEmpty()) {
                var settings=new StructurePlaceSettings().setIgnoreEntities(true).setKnownShape(true)
                        .setLiquidSettings(LiquidSettings.IGNORE_WATERLOGGING);
                check(checked.template().placeInWorld(level,part.origin,part.origin,settings,level.random,FLAGS),
                      "Placement failed "+str(part.spec,"id"));
            }
            placed++;
        }
        void restore(int n) {
            ready(parts.get(n));
            for (var original:backups.get(n)) {
                var p=original.position;
                Clearable.tryClear(level.getBlockEntity(p));
                level.setBlock(p,original.state,FLAGS);
                if (original.nbt!=null) {
                    var be=level.getBlockEntity(p);
                    check(be!=null,"Missing block entity at "+p+" during restore");
                    be.loadWithComponents(original.nbt.copy(),level.registryAccess());
                    be.setChanged();
                }
                check(level.getBlockState(p).equals(original.state),"Block restore failed at "+p);
            }
        }
        void beginRestore() {
            if ("restoring".equals(state)) return;
            error=null;state="restoring";index=backups.size()-1-restored;
        }
        void advance(int batch) {
            check(!state.equals("failed"),"Use retry after checking the failed part");
            if (state.equals("complete")) return;
            long start=System.nanoTime();
            try {
                for (int n=0;n<batch;n++) {
                    if ("restoring".equals(state)) {
                        if (index>=0) {restore(index);restored++;index--;}
                        if (index<0) {state="restored";break;}
                    } else if ("preflight".equals(state)) {
                        validate(parts.get(index));
                        if (++index==parts.size()) {
                            index=0;
                            state="placing";
                            break; // Never write any world data on the validation call.
                        }
                    } else {
                        if(guard!=null) applyReview();
                        else {place(parts.get(index));index++;}
                        if (index==parts.size()) {
                            state="complete";
                            lab.trace.record("layout.placed",null,obj("instanceId",id,"structureId",structureId,
                                    "origin",point(origin),"revision",revision,"parts",placed));
                            break;
                        }
                    }
                    if (System.nanoTime()-start>7_000_000L) break;
                }
            } catch(Exception ex) {resume=state;state="failed";error=ex.toString();}
        }
        JsonObject status() {
            var result=obj("state",state,"instanceId",id,"session",str(lab.bridge.config,"session"),
                    "structureId",structureId,"revision",revision,"layoutSha256",hash,"markerSha256",markerHash,
                    "dimension",level.dimension().location().toString(),"seed",Long.toString(level.getSeed()),
                    "origin",point(origin),"size",point(size),"translated",translated,"space","world",
                    "policy",policy,"entities","ignored","snapshot","written blocks and block entity NBT only",
                    "total",parts.size(),"verified",verified,"placed",placed,"restored",restored,"chunks",chunks.size(),
                    "records",processed,"context",lab.context());
            if(guard!=null){
                result.addProperty("guarded",true);
                result.addProperty("written",backups.stream().mapToInt(List::size).sum());
                if(conflicts!=null) result.add("conflicts",conflicts);
            }
            if (error!=null) {
                result.addProperty("error",error);
                result.addProperty("phase",resume);
                if (index>=0 && index<parts.size()) {
                    result.addProperty("failedPart",str(parts.get(index).spec,"id"));
                    result.add("failedPosition",GSON.toJsonTree(point(parts.get(index).origin)));
                }
            }
            return result;
        }
    }
}
