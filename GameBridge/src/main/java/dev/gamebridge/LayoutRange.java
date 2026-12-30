package dev.gamebridge;

import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.Vec3;
import static dev.gamebridge.CheckedTemplate.*;
import static dev.gamebridge.Jsons.*;

/** Bind a calibration cast to a layout's rollback footprint. Never translates or generates terrain. */
final class LayoutRange {
    final Vec3 from,to,aim;
    final Map<BlockPos,BlockState> patch=new LinkedHashMap<>();
    final String sha256;
    private final Lab lab;
    private final JsonObject binding;
    private final Set<BlockPos> slot=new LinkedHashSet<>();

    LayoutRange(Lab lab,JsonObject a,LivingEntity actor,int wallAt) throws Exception {
        this.lab=lab;
        binding=a.deepCopy();
        from=xyz(a,"start",30000000);
        to=xyz(a,"end",30000000);
        aim=xyz(a,"aim",30000000);
        check(aim.distanceTo(lab.observer.position())<=2.0 && from.distanceTo(aim)+aim.distanceTo(to)
                <=from.distanceTo(to)+.00001,"Aim is off axis or not at the observer");
        check(from.distanceTo(actor.position())<=16 && from.distanceTo(to)>0 && from.distanceTo(to)<=128,
                "Invalid calibration ray");
        var points=a.getAsJsonArray("slot");
        check(points!=null && !points.isEmpty() && points.size()<=128,"Expected 1..128 slot cells");
        for(var v:points)check(slot.add(vector(obj("pos",v),"pos",30000000)),"Duplicate slot cell");
        var required=new HashSet<>(slot);
        required.add(BlockPos.containing(from));
        required.add(actor.blockPosition());
        required.add(lab.observer.blockPosition());
        lab.layout.confirmRange(binding,required);
        check((wallAt>0)==a.has("patch") && wallAt!=0,"Provide a patch only for scheduled insertion");
        if(wallAt<0){sha256=null;return;}
        var spec=a.getAsJsonObject("patch");
        var path=lab.bridge.io.resolve(label(a,"instanceId")).resolve("insert.nbt");
        check(!Files.isSymbolicLink(path.getParent()) && path.getParent().toRealPath().getParent()
                .equals(lab.bridge.io.toRealPath()) && str(spec,"sha256").matches("[a-f0-9]{64}"),
                "Expected a pinned layout patch");
        var nbt=CheckedTemplate.read(path,lab.level,spec,1048576,true);
        var origin=vector(spec,"world",30000000);
        for(var entry:nbt.reviewedStates().entrySet()){
            var pos=origin.offset(entry.getKey());
            check(entry.getValue().is(Blocks.STONE) && slot.contains(pos),"Expected a stone-only slot patch");
            patch.put(pos,entry.getValue());
        }
        check(patch.keySet().equals(slot),"Patch must cover the complete slot");
        sha256=nbt.sha256();
        emptySlot();
    }

    private void emptySlot(){
        lab.layout.confirmRange(binding,slot);
        for(var p:slot)check(lab.level.getBlockState(p).is(Blocks.AIR) && lab.level.getBlockEntity(p)==null,
                "Expected empty slot at "+p);
    }
    void insert(){
        // Only the already-validated palette is applied. Recheck every cell before the first write.
        emptySlot();
        for(var e:patch.entrySet())lab.level.setBlockAndUpdate(e.getKey(),e.getValue());
    }
    void sample(JsonObject row){
        lab.layout.confirmRange(binding,Set.of());
        var src=lab.level.getChunkSource();
        int x0=BlockPos.containing(from).getX()>>4, z0=BlockPos.containing(from).getZ()>>4;
        int x1=BlockPos.containing(to).getX()>>4, z1=BlockPos.containing(to).getZ()>>4;
        for(int x=Math.min(x0,x1);x<=Math.max(x0,x1);x++)
            for(int z=Math.min(z0,z1);z<=Math.max(z0,z1);z++)
                check(src.getChunkNow(x,z)!=null,"Ray crossed an unloaded chunk");
        var cells=new JsonArray();
        for(var p:slot){
            var chunk=src.getChunkNow(p.getX()>>4,p.getZ()>>4);
            check(chunk!=null,"Unloaded slot at "+p);
            cells.add(obj("cell",point(p),"state",BlockStateParser.serialize(chunk.getBlockState(p))));
        }
        row.add("slot",cells);
        row.addProperty("instanceId",str(binding,"instanceId"));
    }
}
