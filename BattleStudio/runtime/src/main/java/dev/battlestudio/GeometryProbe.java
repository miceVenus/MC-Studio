package dev.battlestudio;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.function.BiConsumer;
import net.minecraft.core.BlockPos;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.Pose;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

import static dev.battlestudio.CombatLab.fields;

/** Read-only, bounded tests of vanilla block shapes and standing player boxes. */
final class GeometryProbe {
    private static Vec3 vector(JsonArray values, double limit) {
        if (values.size() != 3) throw new IllegalArgumentException("Expected xyz");
        var v = new Vec3(values.get(0).getAsDouble(), values.get(1).getAsDouble(), values.get(2).getAsDouble());
        if (!(v.lengthSqr() <= limit * limit)) throw new IllegalArgumentException("Point outside probe area");
        return v;
    }

    private static BlockHitResult clip(ServerPlayer player, Vec3 from, Vec3 to) {
        return player.serverLevel().clip(new ClipContext(from, to, ClipContext.Block.COLLIDER,
            ClipContext.Fluid.NONE, player));
    }

    /** A short server-side sample of the real observer. It never applies damage. */
    static final class Watch {
        final long start;
        private final ServerPlayer player;
        private final ServerLevel level;
        private final Vec3 origin, from, to;
        private final int ticks;
        private final double pad;
        private long last;

        Watch(ServerPlayer player, JsonObject args) {
            this.player = player;
            level = player.serverLevel();
            origin = Vec3.atLowerCornerOf(BlockPos.containing(vector(args.getAsJsonArray("worldPos"), 50000000)));
            from = origin.add(vector(args.getAsJsonArray("start"), 32));
            to = origin.add(vector(args.getAsJsonArray("end"), 32));
            ticks = args.get("ticks").getAsInt();
            pad = args.get("inflation").getAsDouble();
            if (ticks < 1 || ticks > 256 || !(pad >= 0 && pad <= 8))
                throw new IllegalArgumentException("Invalid observation bounds");
            last = start = level.getGameTime();
        }

        boolean update(MinecraftServer server, BiConsumer<Entity, JsonObject> sink) {
            if (server != player.getServer() || server.isPublished() || player.isRemoved()
                    || player.level() != level || !player.isAlive()) return false;
            long time = level.getGameTime();
            if (time == last) return true;
            if (time < start || time > start + ticks) return false;
            last = time;
            var box = player.getBoundingBox();
            var shape = box.inflate(pad);
            var end = clip(player, from, to).getLocation();
            var p = player.position().subtract(origin);
            sink.accept(player, fields("event", "battlestudio.ray", "offset", time - start - 1,
                "feet", new double[]{p.x, p.y, p.z}, "onGround", player.onGround(),
                "contact", shape.contains(from) || shape.clip(from, end).isPresent(),
                "clear", clip(player, from, box.getCenter()).getType() == HitResult.Type.MISS));
            return time < start + ticks;
        }
    }

    static JsonObject sample(ServerPlayer player, JsonObject args) {
        var base = BlockPos.containing(vector(args.getAsJsonArray("worldPos"), 50000000));
        var origin = Vec3.atLowerCornerOf(base);
        var queries = args.getAsJsonArray("queries");
        if (queries.isEmpty() || queries.size() > 256) throw new IllegalArgumentException("Expected 1..256 probes");
        var rows = new JsonArray();
        for (var entry : queries) {
            var q = entry.getAsJsonObject();
            var from = origin.add(vector(q.getAsJsonArray("start"), 32));
            var to = origin.add(vector(q.getAsJsonArray("end"), 32));
            var feet = origin.add(vector(q.getAsJsonArray("feet"), 32));
            double pad = q.get("inflation").getAsDouble();
            if (!(pad >= 0 && pad <= 8)) throw new IllegalArgumentException("Invalid inflation");
            var box = player.getDimensions(Pose.STANDING).makeBoundingBox(feet);
            var hit = clip(player, from, to);
            boolean blocked = hit.getType() == HitResult.Type.BLOCK;
            var end = blocked ? hit.getLocation() : to;
            var expanded = box.inflate(pad);
            var local = end.subtract(origin);
            var block = hit.getBlockPos().subtract(base);
            rows.add(fields("contact", expanded.contains(from) || expanded.clip(from, end).isPresent(),
                "clear", clip(player, from, box.getCenter()).getType() == HitResult.Type.MISS,
                "block", blocked ? new int[]{block.getX(), block.getY(), block.getZ()} : null,
                "endpoint", new double[]{local.x, local.y, local.z}));
        }
        return fields("gameTime", player.serverLevel().getGameTime(), "rows", rows);
    }
}
