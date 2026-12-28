package dev.gamebridge;

import com.google.gson.*;
import com.mojang.brigadier.StringReader;
import java.util.*;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.state.BlockState;
import static dev.gamebridge.CheckedTemplate.*;
import static dev.gamebridge.Jsons.*;

/** Server-thread comparison. No chunk creation, no NBT mutation and no client-side defaults. */
final class ReviewBlocks {
    static final int LIMIT=2048;
    final Map<BlockPos,BlockState> expected=new LinkedHashMap<>();
    final Map<BlockPos,BlockState> after=new LinkedHashMap<>();
    final ServerLevel level;

    static void context(Lab lab,JsonObject a){
        check(str(lab.bridge.config,"session").equals(str(a,"session")),"Review session changed");
        check(a.has("seed") && GridSampler.dimension(lab,a)==lab.level,"Review requires the current dimension and seed");
        check(lab.level.getServer().tickRateManager().isFrozen(),"Freeze before reviewing blocks");
    }
    private static BlockState parse(String value) throws Exception {
        check(value.length()<=512,"Oversized block state");
        var input=new StringReader(value);
        var parsed=BlockStateParser.parseForBlock(BuiltInRegistries.BLOCK.asLookup(),input,false).blockState();
        check(!input.canRead(),"Trailing characters in block state "+value);
        return parsed;
    }
    ReviewBlocks(Lab lab,JsonObject a,boolean changes) throws Exception {
        context(lab,a);
        level=lab.level;
        var list=a.getAsJsonArray(changes?"changes":"cells");
        check(list!=null && !list.isEmpty() && list.size()<=LIMIT,"Expected 1.."+LIMIT+" review cells");
        for(var value:list){
            var row=value.getAsJsonObject();
            var p=vector(row,"at",30000000);
            check(!expected.containsKey(p),"Duplicate review position "+p);
            expected.put(p,changes?parse(str(row,"before")):row.has("state")?parse(str(row,"state")):null);
            if(changes) after.put(p,parse(str(row,"after")));
        }
    }
    JsonObject compare(){
        var results=new JsonArray();
        var conflicts=new JsonArray();
        for(var entry:expected.entrySet()){
            var p=entry.getKey();
            var want=entry.getValue();
            var row=obj("at",point(p),"expected",want==null?null:BlockStateParser.serialize(want));
            var chunk=level.getChunkSource().getChunkNow(p.getX()>>4,p.getZ()>>4);
            String problem=null;
            if(!level.isInWorldBounds(p) || !level.getWorldBorder().isWithinBounds(p)) problem="outside_world";
            else if(chunk==null) problem="chunk_unloaded";
            else{
                var actual=chunk.getBlockState(p);
                row.addProperty("state",BlockStateParser.serialize(actual));
                if(actual.hasBlockEntity() || level.getBlockEntity(p)!=null) problem="protected_block_entity";
                else if(want!=null && !want.equals(actual)) problem="state_mismatch";
            }
            if(problem!=null){
                row.addProperty("reason",problem);
                conflicts.add(row);
            }
            results.add(row);
        }
        return obj("ok",conflicts.isEmpty(),"cells",results,"conflicts",conflicts,
            "dimension",level.dimension().location().toString(),"seed",Long.toString(level.getSeed()),
            "tick",level.getGameTime(),"lightPending",level.getChunkSource().getLightEngine().hasLightWork());
    }
}
