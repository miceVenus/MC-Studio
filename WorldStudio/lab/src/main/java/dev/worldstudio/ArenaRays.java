package dev.worldstudio;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.util.List;
import java.util.function.Function;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.world.level.BlockGetter;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.material.FluidState;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.shapes.CollisionContext;

/** Both probes use the game's clipper. A missing chunk aborts a ray instead of fetching terrain. */
public record ArenaRays(int floor, int height, Function<BlockPos, BlockState> lookup) implements BlockGetter {
    private static final Gson GSON = new Gson();

    @Override public int getMinBuildHeight() { return floor; }
    @Override public int getHeight() { return height; }
    @Override public BlockEntity getBlockEntity(BlockPos pos) { return null; }
    @Override public FluidState getFluidState(BlockPos pos) { return getBlockState(pos).getFluidState(); }
    @Override public BlockState getBlockState(BlockPos pos) {
        var state = lookup.apply(pos);
        if (state == null) throw new MissingColumn();
        return state;
    }

    private static final class MissingColumn extends RuntimeException {}

    private static Vec3 point(JsonObject ray, String key) {
        var xyz = ray.getAsJsonArray(key);
        if (xyz.size() != 3) throw new IllegalArgumentException("Expected XYZ");
        var v = new Vec3(xyz.get(0).getAsDouble(), xyz.get(1).getAsDouble(), xyz.get(2).getAsDouble());
        if (!(Math.abs(v.x)<29999984 && Math.abs(v.z)<29999984 && Math.abs(v.y)<30000000)) {
            throw new IllegalArgumentException("Ray outside world");
        }
        return v;
    }

    public JsonObject sample(JsonObject rays) {
        if (rays.size()<1 || rays.size()>18) throw new IllegalArgumentException("Expected 1..18 rays");
        var out = new JsonObject();
        for (var entry : rays.entrySet()) {
            var spec = entry.getValue().getAsJsonObject();
            var a = point(spec,"start");
            var b = point(spec,"end");
            if (a.distanceTo(b)>400) throw new IllegalArgumentException("Ray too long");
            var row = new JsonObject();
            try {
                var hit = clip(new ClipContext(a, b, ClipContext.Block.COLLIDER, ClipContext.Fluid.NONE,
                                               CollisionContext.empty()));
                var p = hit.getLocation();
                boolean blocked = hit.getType() == HitResult.Type.BLOCK;
                row.addProperty("status", blocked ? "blocked" : "clear");
                row.add("end", GSON.toJsonTree(List.of(p.x,p.y,p.z)));
                row.addProperty("distance", a.distanceTo(p));
                if (blocked) {
                    var cell = hit.getBlockPos();
                    row.add("at", GSON.toJsonTree(List.of(cell.getX(),cell.getY(),cell.getZ())));
                    row.addProperty("state", BlockStateParser.serialize(getBlockState(cell)));
                }
            } catch (MissingColumn e) {
                row.addProperty("status","unknown");
                row.addProperty("reason","unloaded");
            }
            out.add(entry.getKey(),row);
        }
        return out;
    }
}
