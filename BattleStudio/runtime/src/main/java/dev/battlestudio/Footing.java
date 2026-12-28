package dev.battlestudio;

import net.minecraft.client.player.LocalPlayer;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

/** Bounded, same-floor probes. No chunk generation, path teleportation or changes to terrain. */
final class Footing {
    static boolean clear(LocalPlayer p, Vec3 offset) {
        var box = p.getBoundingBox().move(offset).deflate(.01, 0, .01);
        var level = p.level();
        return level.hasChunkAt(p.blockPosition().offset((int)Math.floor(offset.x), 0, (int)Math.floor(offset.z)))
            && level.getWorldBorder().isWithinBounds(box)
            && level.noCollision(p, box) && !level.containsAnyLiquid(box)
            && !level.noCollision(p, box.move(0, -.45, 0));
    }

    static boolean walkable(LocalPlayer p, Vec3 offset) {
        int steps = (int)Math.ceil(offset.length() / .35);
        for (int i = 1; i <= steps; i++)
            if (!clear(p, offset.scale((double)i / steps))) return false;
        return true;
    }

    private static boolean blocked(LocalPlayer p, Vec3 from, Vec3 to) {
        return p.level().clip(new ClipContext(from, to, ClipContext.Block.COLLIDER,
            ClipContext.Fluid.NONE, p)).getType() == HitResult.Type.BLOCK;
    }

    static boolean covered(LocalPlayer p, LivingEntity target, Vec3 location) {
        var eye = target.getEyePosition();
        return blocked(p, eye, location.add(0, p.getEyeHeight(), 0))
            && blocked(p, eye, location.add(0, .85, 0));
    }

    // Prefer a short direct walk over backing into an unobserved corner.
    static Vec3 find(LocalPlayer p, LivingEntity target, Vec3 forward, int side, boolean hide) {
        for (int radius = 1; radius <= 5; radius++) {
            for (int degree : new int[]{90, -90, 135, -135, 45, -45, 180, 0}) {
                Vec3 offset = forward.yRot((float)Math.toRadians(degree * side)).scale(radius);
                Vec3 dest = p.position().add(offset);
                if (dest.distanceToSqr(target.position()) < 4 || !p.level().hasChunkAt(
                        net.minecraft.core.BlockPos.containing(dest))) continue;
                boolean valid = hide ? covered(p, target, dest)
                    : !blocked(p, dest.add(0, p.getEyeHeight(), 0), target.getBoundingBox().getCenter());
                if (valid && walkable(p, offset)) return dest;
            }
        }
        return null;
    }
}
