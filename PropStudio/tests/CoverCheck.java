package dev.propstudio.mod_brassworks;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.gametest.framework.GameTestGenerator;
import net.minecraft.gametest.framework.GameTestHelper;
import net.minecraft.gametest.framework.TestFunction;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.entity.decoration.ArmorStand;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Rotation;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.shapes.CollisionContext;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.tick.LevelTickEvent;
import net.neoforged.neoforge.gametest.GameTestHolder;

/** Runs only in the disposable probe project. GameTest runs after LevelTickEvent.Post. */
@GameTestHolder("brassworks")
public final class CoverCheck {
    @GameTestGenerator
    public static List<TestFunction> cases() {
        return List.of(new TestFunction("brassworks", "shutter", "brassworks:empty", Rotation.NONE,
            100, 1L, true, CoverCheck::start));
    }

    record Sample(int tick, long worldTick, String facing, List<Integer> origin, PropActions.State motion,
                  boolean open, boolean blocked, List<Double> hit, List<Double> beacon, Reading beforeTimers) {}

    record Reading(long worldTick, boolean open, boolean blocked, List<Double> hit) {}

    private static List<Double> coords(Vec3 p) { return List.of(p.x, p.y, p.z); }

    private static void start(GameTestHelper test) {
        var rows = new ArrayList<Sample>();
        var level = test.getLevel();
        for (var face : Direction.Plane.HORIZONTAL) {
            var pos = test.absolutePos(new BlockPos(2 + (face.get2DDataValue() % 2) * 5,
                                                     2, 2 + (face.get2DDataValue() / 2) * 5));
            var closed = StudioProps.block("brass_shutter").defaultBlockState()
                .setValue(Custom_brass_shutter.P_FACING, face);
            level.setBlock(pos, closed, Block.UPDATE_ALL);
            // A consumer resolving an attack before the post-tick timer can see the old shape.
            Reading[] early = new Reading[1];
            Consumer<LevelTickEvent.Post> observer = event -> {
                if (event.getLevel() == level) early[0] = cast(level, pos, face, test);
            };
            NeoForge.EVENT_BUS.addListener(EventPriority.HIGHEST, LevelTickEvent.Post.class, observer);
            for (int i = 0; i <= 20; ++i) {
                int tick = i;
                test.runAfterDelay(i + 2, () -> {
                    if (tick == 0) request(test, pos, true);
                    sample(test, rows, pos, face, tick, early[0]);
                    if (tick == 10) request(test, pos, false);
                    if (tick == 20) NeoForge.EVENT_BUS.unregister(observer);
                });
            }
            if (face == Direction.SOUTH) interrupts(test, pos, closed);
        }
        test.runAfterDelay(64, () -> {
            test.assertTrue(rows.size() == 84 && PropActions.pending(level) == 0, "missing frames or stale timers");
            try {
                Files.writeString(Path.of("readback.json"), new Gson().toJson(rows));
            } catch (IOException ex) {
                throw new IllegalStateException(ex);
            }
            test.succeed();
        });
    }

    private static void request(GameTestHelper test, BlockPos pos, boolean opening) {
        var level = test.getLevel();
        var s = PropActions.state(level, pos, "main").orElseThrow();
        test.assertTrue(PropActions.request(level, pos, "main", opening, s.instance(), s.revision()),
                        "request rejected at " + test.getTick());
    }

    private static Reading cast(ServerLevel level, BlockPos pos, Direction face, GameTestHelper test) {
        var state = level.getBlockState(pos);
        var from = Vec3.atCenterOf(pos).relative(face, -1);
        var to = Vec3.atCenterOf(pos).relative(face, 1);
        var result = level.clip(new ClipContext(from, to, ClipContext.Block.COLLIDER,
            ClipContext.Fluid.NONE, CollisionContext.empty()));
        boolean blocked = result.getType() == HitResult.Type.BLOCK;
        boolean open = state.getValue(Custom_brass_shutter.P_OPEN);
        test.assertTrue(!blocked || result.getBlockPos().equals(pos), "unrelated obstacle");
        return new Reading(level.getGameTime(), open, blocked, blocked ? coords(result.getLocation()) : null);
    }

    private static void sample(GameTestHelper test, List<Sample> rows, BlockPos pos, Direction face,
                               int tick, Reading before) {
        var level = test.getLevel();
        var now = cast(level, pos, face, test);
        var s = PropActions.state(level, pos, "main").orElseThrow();
        int expected = tick <= 10 ? tick : 20 - tick;
        String where = face + " at " + tick + " (" + s + ")";
        test.assertTrue(s.phase() == expected && now.open() == (expected >= 7), "phase/state " + where);
        test.assertTrue(s.moving() == (tick != 10 && tick != 20), "settle " + where);
        test.assertTrue(now.blocked() != now.open(), "ray " + where);
        test.assertTrue(before != null && before.worldTick() == now.worldTick() && before.open() != before.blocked()
                && before.open() == (tick >= 8 && tick <= 14), "pre-commit ray " + where);
        rows.add(new Sample(tick, level.getGameTime(), face.getName(),
            List.of(pos.getX(), pos.getY(), pos.getZ()), s, now.open(), now.blocked(),
            now.hit(), coords(PropActions.socket(level, pos, "beacon").orElseThrow()), before));
    }

    private static void expect(GameTestHelper test, BlockPos pos, int phase, boolean moving) {
        var level = test.getLevel();
        var s = PropActions.state(level, pos, "main").orElseThrow();
        test.assertTrue(s.phase() == phase && s.moving() == moving
            && level.getBlockState(pos).getValue(Custom_brass_shutter.P_OPEN) == (phase >= 7)
            && PropActions.pending(level) == (moving ? 1 : 0), "unexpected state at " + test.getTick() + " " + s);
    }

    private static void interrupts(GameTestHelper test, BlockPos pos, BlockState closed) {
        ServerLevel level = test.getLevel();
        test.runAfterDelay(23, () -> request(test, pos, true));
        test.runAfterDelay(26, () -> request(test, pos, false));
        test.runAfterDelay(29, () -> expect(test, pos, 0, false));
        test.runAfterDelay(30, () -> request(test, pos, true));
        test.runAfterDelay(37, () -> {
            expect(test, pos, 7, true);
            request(test, pos, false);
        });
        test.runAfterDelay(38, () -> expect(test, pos, 6, true));
        test.runAfterDelay(44, () -> {
            expect(test, pos, 0, false);
            request(test, pos, true);
        });
        // Remove a live instance. Restore the saved track on a new BE first before
        // the boundary, then again after both the boundary and the endpoint.
        var tag = new CompoundTag();
        test.runAfterDelay(47, () -> {
            var data = FixtureData.get(level, pos);
            data.motion.save(tag);
            var old = PropActions.state(level, pos, "main").orElseThrow();
            level.removeBlock(pos, false);
            test.assertTrue(PropActions.pending(level) == 0, "stale queue after removal");
            level.setBlock(pos, closed, Block.UPDATE_ALL);
            test.assertTrue(!PropActions.request(level, pos, "main", true, old.instance(), 0), "stale request accepted");
        });
        test.runAfterDelay(49, () -> FixtureData.get(level, pos).motion.load(tag));
        test.runAfterDelay(51, () -> expect(test, pos, 7, true));
        test.runAfterDelay(52, () -> level.removeBlock(pos, false));
        test.runAfterDelay(53, () -> level.setBlock(pos, closed, Block.UPDATE_ALL));
        test.runAfterDelay(55, () -> {
            FixtureData.get(level, pos).motion.load(tag);
            expect(test, pos, 10, false);
            var stand = new ArmorStand(level, pos.getX() + .5, pos.getY(), pos.getZ() + .125);
            stand.setNoGravity(true);
            level.addFreshEntity(stand);
            request(test, pos, false);
        });
        test.runAfterDelay(60, () -> expect(test, pos, 10, false));
    }
}
