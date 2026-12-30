package dev.worldstudio;

import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import net.minecraft.SharedConstants;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;

/** Development-only oracle. Materialize the placement in memory without booting a game or server. */
public final class ArenaCheck {
    private static final Gson G = new Gson();

    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var result = new JsonArray();
        for (var plan : JsonParser.parseString(Files.readString(Path.of(args[0]))).getAsJsonArray()) {
            result.add(sample(plan.getAsJsonObject()));
        }
        try (var writer = Files.newBufferedWriter(Path.of(args[1]), StandardOpenOption.CREATE_NEW)) {
            G.toJson(result, writer);
        }
    }

    private static JsonObject sample(JsonObject plan) throws Exception {
        var volume = new HashMap<BlockPos,BlockState>();
        long count = 0;
        for (var item : plan.getAsJsonArray("fills")) {
            var fill = item.getAsJsonObject();
            var a = G.fromJson(fill.get("box"),int[].class);
            var state = BlockStateParser.parseForBlock(BuiltInRegistries.BLOCK.asLookup(),
                    fill.get("state").getAsString(),false).blockState();
            for (var p : BlockPos.betweenClosed(a[0],a[1],a[2],a[3],a[4],a[5])) {
                if (++count>200000) throw new IllegalArgumentException("Too many blocks");
                volume.put(p.immutable(),state);
            }
        }
        var world = new ArenaRays(-64,384,p -> volume.getOrDefault(p,Blocks.AIR.defaultBlockState()));
        var result = new JsonObject();
        result.add("revision",plan.get("revision"));
        result.add("rays",world.sample(plan.getAsJsonObject("rays")));
        var bounds = G.fromJson(plan.get("bounds"),int[].class);
        var palette = new LinkedHashMap<BlockState,Integer>();
        var indices = new int[volume.size()];
        int i = 0;
        for (int z=bounds[2]; z<=bounds[5]; z++)
            for (int x=bounds[0]; x<=bounds[3]; x++)
                for (int y=bounds[1]; y<=bounds[4]; y++) {
                    var block = world.getBlockState(new BlockPos(x,y,z));
                    indices[i++] = palette.computeIfAbsent(block,k -> palette.size());
                }
        result.add("indices",G.toJsonTree(indices));
        result.add("palette",G.toJsonTree(palette.keySet().stream().map(BlockStateParser::serialize).toList()));
        return result;
    }
}
