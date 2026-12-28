package dev.battlestudio;

import com.google.gson.JsonObject;
import java.util.HashSet;
import java.util.Random;
import java.util.Set;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.projectile.Projectile;
import net.minecraft.world.item.BowItem;
import net.minecraft.world.item.UseAnim;
import net.minecraft.world.phys.EntityHitResult;
import net.minecraft.world.phys.Vec3;
import static dev.battlestudio.CombatLab.fields;

/** Decisions are made on the client thread from visible local state and explicitly configured cues. */
final class Pilot {
    private final Set<KeyMapping> held = new HashSet<>();
    private Fight fight;

    void tick(CombatLab.Match m) {
        if (m == null || m.outcome != null || m.error != null) {
            release();
            return;
        }
        if (m.tick == 0) return;
        var mc = Minecraft.getInstance();
        var p = mc.player;
        if (p == null || !p.getUUID().equals(m.owner) || mc.getCameraEntity() != p ||
            mc.screen != null || mc.getOverlay() != null || mc.getSingleplayerServer() == null) {
            m.error = "player_not_ready";
            release();
            return;
        }
        try {
            if (fight == null || fight.m != m) {
                release();
                fight = new Fight(m, p);
            }
            if (fight.last == m.tick) return;
            fight.last = m.tick;
            var e = p.level().getEntity(m.networkId);
            if (!(e instanceof LivingEntity mob) || !mob.getUUID().equals(m.uuid)) {
                keys(Set.of());
                if (++fight.untracked > 10) m.error = "target_untracked";
                return;
            }
            fight.untracked = 0;
            fight.drive(mc, p, mob);
        } catch (RuntimeException error) {
            m.error = "controller_error: " + error;
            release();
        }
    }

    void finish(CombatLab.Match m) {
        if (fight != null && fight.m == m) release();
    }

    void release() {
        keys(Set.of());
        if (fight != null) {
            var p = Minecraft.getInstance().player;
            if (p != null && p.getUUID().equals(fight.m.owner))
                p.getInventory().selected = fight.original;
            fight = null;
        }
    }

    private void keys(Set<KeyMapping> wanted) {
        for (var key : held) if (!wanted.contains(key)) key.setDown(false);
        for (var key : wanted) {
            if (key.isUnbound()) throw new IllegalStateException("Unbound key " + key.getName());
            if (!held.contains(key) && key == Minecraft.getInstance().options.keyUse)
                KeyMapping.click(key.getKey());
            key.setDown(true);
        }
        held.clear();
        held.addAll(wanted);
    }

    private final class Fight {
        final CombatLab.Match m;
        final JsonObject c;
        final Random rng;
        final boolean bow, shield, dodge, cover;
        final int original, weapon, food;
        final double preferred;
        int last, untracked, side, nextAttack, nextDefense, defendAt = -1, dodgeEnd, guardEnd;
        int nextCover, coverEnd, eatEnd, lastMeal, nextMeal, retreatEnd, nextRetreat, blocked;
        int nextAim, lostSight, stuck;
        float yawError, pitchError;
        boolean swinging, using, close, eating;
        String previous = "";
        Vec3 destination, prior;
        final Set<Integer> seen = new HashSet<>();

        Fight(CombatLab.Match job, LocalPlayer p) {
            m = job;
            c = m.config;
            rng = new Random(c.get("seed").getAsLong());
            side = rng.nextBoolean() ? 1 : -1;
            original = p.getInventory().selected;
            weapon = n("weapon_slot") == 0 ? original : n("weapon_slot") - 1;
            food = n("food_slot") - 1;
            if (weapon < 0 || weapon > 8 || food > 8 || food == weapon)
                throw new IllegalArgumentException("Use distinct hotbar slots");
            bow = flag("bow");
            shield = flag("shield");
            dodge = flag("strafe");
            cover = flag("seek_cover");
            preferred = d("preferred_distance");
        }

        int n(String key) { return c.get(key).getAsInt(); }
        double d(String key) { return c.get(key).getAsDouble(); }
        boolean flag(String key) { return c.get(key).getAsBoolean(); }

        void warn(LocalPlayer p, String source) {
            if (last < nextDefense || defendAt >= 0) return;
            m.warnings++;
            boolean miss = rng.nextDouble() < d("mistake_chance");
            if (!miss) defendAt = last + n("reaction_ticks");
            nextDefense = last + n("reaction_ticks") + n("cooldown_ticks");
            m.record(p, "warning", fields("source", source, "miss", miss, "respondAt", defendAt));
        }

        void sense(LocalPlayer p, LivingEntity target, double gap) {
            String external = m.cue;
            if (external != null) {
                m.cue = null;
                warn(p, external);
            }
            if (flag("sense_use") && target.isUsingItem() && !using) warn(p, "using");
            if (flag("sense_swing") && target.swinging && !swinging) warn(p, "swing");
            // A shield user can preempt the first close strike even if the mob has no wind-up.
            if (shield && gap <= 3.2 && !close) warn(p, "approach");
            close = gap <= 3.2;
            using = target.isUsingItem();
            swinging = target.swinging;
            if (flag("sense_projectile")) {
                for (var projectile : p.level().getEntitiesOfClass(Projectile.class, p.getBoundingBox().inflate(16))) {
                    if (projectile.getOwner() != target || seen.contains(projectile.getId())) continue;
                    Vec3 v = projectile.getDeltaMovement();
                    if (v.lengthSqr() < .01) continue;
                    double eta = p.getBoundingBox().getCenter().subtract(projectile.position()).dot(v) / v.lengthSqr();
                    if (eta > 0 && eta < 22 && p.getBoundingBox().inflate(1.2)
                            .contains(projectile.position().add(v.scale(eta)))) {
                        seen.add(projectile.getId());
                        warn(p, "projectile");
                    }
                }
            }
        }

        void aim(Minecraft mc, LocalPlayer p, LivingEntity mob) {
            Vec3 center = mob.getBoundingBox().getCenter();
            // For large bosses aim at the closest reachable surface, not at a high pivot.
            if (!bow) {
                var box = mob.getBoundingBox();
                var eye = p.getEyePosition();
                center = new Vec3(Mth.clamp(eye.x, box.minX, box.maxX),
                    Mth.clamp(eye.y, box.minY, box.maxY), Mth.clamp(eye.z, box.minZ, box.maxZ)).lerp(center, .06);
            } else {
                double flight = Math.min(16, center.distanceTo(p.getEyePosition()) / 3.0);
                center = center.add(mob.getDeltaMovement().scale(flight)).add(0, .025 * flight * flight, 0);
            }
            if (last >= nextAim) {
                yawError = (float)((2 * rng.nextDouble() - 1) * d("aim_error"));
                pitchError = (float)((2 * rng.nextDouble() - 1) * d("aim_error"));
                nextAim = last + 5;
            }
            var delta = center.subtract(p.getEyePosition());
            p.setYRot((float)Math.toDegrees(Math.atan2(-delta.x, delta.z)) + yawError);
            p.setXRot(Mth.clamp((float)-Math.toDegrees(Math.atan2(delta.y, delta.horizontalDistance())) + pitchError, -90, 90));
            p.yRotO = p.getYRot();
            p.xRotO = p.getXRot();
            mc.gameRenderer.pick(1);
        }

        void drive(Minecraft mc, LocalPlayer p, LivingEntity mob) {
            m.decisions++;
            var options = mc.options;
            var want = new HashSet<KeyMapping>();
            Vec3 delta = mob.position().subtract(p.position()).multiply(1, 0, 1);
            Vec3 front = delta.horizontalDistance() < .01 ? Vec3.directionFromRotation(0, p.getYRot()) : delta.normalize();
            Vec3 left = new Vec3(front.z, 0, -front.x);
            double distance = delta.length();
            double gap = Math.sqrt(mob.getBoundingBox().distanceToSqr(p.getEyePosition()));
            boolean sight = p.hasLineOfSight(mob);
            double ratio = p.getHealth() / p.getMaxHealth();
            sense(p, mob, gap);

            if (defendAt >= 0 && last >= defendAt) {
                defendAt = -1;
                if (dodge) {
                    side *= -1;
                    if (!Footing.walkable(p, left.scale(side * 1.3))) side *= -1;
                    dodgeEnd = last + n("dodge_ticks");
                    m.dodges++;
                }
                if (shield) {
                    guardEnd = last + n("guard_ticks");
                    m.guards++;
                }
                if (cover) coverEnd = last + n("guard_ticks");
            }
            if (ratio <= d("retreat_below") && last >= nextRetreat) {
                retreatEnd = last + 30;
                nextRetreat = last + 100;
            }
            if (eating && (last >= eatEnd || lastMeal != m.meals ||
                    (last > eatEnd - 60 && !p.isUsingItem() && !p.getMainHandItem().isEmpty()))) {
                eating = false;
                nextMeal = last + 50;
            }
            if (!eating && food >= 0 && last >= nextMeal && ratio <= d("eat_below")) {
                var stack = p.getInventory().getItem(food);
                var props = stack.getFoodProperties(p);
                if (props != null && p.canEat(props.canAlwaysEat())) {
                    eating = true;
                    lastMeal = m.meals;
                    eatEnd = last + 68;
                } else {
                    nextMeal = last + 20;
                    m.record(p, "skip_food", fields("reason", props == null ? "no_food" : "not_hungry"));
                }
            }

            boolean retreat = eating || last < retreatEnd;
            boolean guard = !eating && last < guardEnd;
            boolean evade = last < dodgeEnd;
            boolean hide = cover && (retreat || last < coverEnd);
            if (!sight) lostSight++; else lostSight = 0;
            boolean peek = !hide && !sight && lostSight > 2;
            if (!hide && !peek) destination = null;
            boolean safe = hide && Footing.covered(p, mob, p.position());
            if (safe) m.covered++;
            if (p.isBlocking()) m.blocking++;
            if ((peek || hide && !safe) && p.onGround() && last >= nextCover) {
                destination = Footing.find(p, mob, front, side, hide);
                nextCover = last + 10;
                if (hide && destination != null) m.covers++;
            }
            if (destination != null && p.position().distanceToSqr(destination) < .24) destination = null;

            int selected = eating ? food : weapon;
            boolean swapping = p.getInventory().selected != selected;
            if (swapping) {
                var slotKey = options.keyHotbarSlots[selected];
                if (slotKey.isUnbound()) throw new IllegalStateException("Unbound hotbar key");
                KeyMapping.click(slotKey.getKey());
            }
            var main = p.getMainHandItem();
            aim(mc, p, mob);
            boolean hit = mc.hitResult instanceof EntityHitResult h && h.getEntity() == mob;
            Vec3 move = Vec3.ZERO;
            String state;
            if (safe) state = "covered";
            else if (destination != null && (hide || peek)) {
                state = hide ? "seek_cover" : "peek";
                move = destination.subtract(p.position()).multiply(1,0,1).normalize();
            } else if (evade) {
                state = "dodge";
                move = left.scale(side);
            } else if (retreat) {
                state = "retreat";
                move = front.scale(-1);
            } else if (guard) state = "guard";
            else if (bow) {
                state = "kite";
                double advance = distance < preferred - 1 ? -1 : distance > preferred + 1 ? 1 : 0;
                move = front.scale(advance).add(left.scale(side)).normalize();
            } else {
                state = "pursue";
                if (!hit || distance > preferred) move = front;
                else if (distance < preferred - .7) move = front.scale(-1);
            }
            if (p.onGround() && move.lengthSqr() > 0) {
                stuck = prior != null && prior.distanceToSqr(p.position()) < .001 ? stuck + 1 : 0;
                if (!Footing.walkable(p, move.scale(.8)) || stuck >= 6) {
                    if (++blocked % 8 == 1) side *= -1;
                    if (Footing.walkable(p, left.scale(side * .9))) move = left.scale(side);
                    else if (Footing.walkable(p, left.scale(-side * .9))) move = left.scale(-side);
                    else move = Vec3.ZERO;
                    if (stuck >= 6) destination = null;
                } else blocked = 0;
            }
            prior = p.position();
            if (move.dot(front) > .38) want.add(options.keyUp);
            if (move.dot(front) < -.38) want.add(options.keyDown);
            if (move.dot(left) > .38) want.add(options.keyLeft);
            if (move.dot(left) < -.38) want.add(options.keyRight);
            if (flag("sprint_chase") && want.contains(options.keyUp) && distance > preferred + 2 && !bow)
                want.add(options.keySprint);

            if (swapping) state = "select_slot";
            else if (eating) {
                state += "+eat";
                want.add(options.keyUse);
            } else if (guard) {
                if (p.getOffhandItem().getUseAnimation() != UseAnim.BLOCK) m.error = "missing_shield";
                else want.add(options.keyUse);
            } else if (bow) {
                if (!(main.getItem() instanceof BowItem)) m.error = "missing_bow";
                else if (!p.isUsingItem() && p.getProjectile(main).isEmpty()) m.error = "no_arrows";
                else if (p.isUsingItem() && p.getTicksUsingItem() >= 20 && sight && !hide) {
                    m.shots++;
                    state = "shoot";
                    nextAttack = last + 3;
                } else if (p.isUsingItem() || (last >= nextAttack && (sight || hide))) want.add(options.keyUse);
            } else if (!retreat && !evade && !hide && hit && sight && last >= nextAttack &&
                       (!flag("respect_attack_cooldown") || p.getAttackStrengthScale(.5f) >= .99f)) {
                KeyMapping.click(options.keyAttack.getKey());
                nextAttack = last + n("attack_interval");
                m.swings++;
                state = "attack";
            }
            keys(want);
            if (!previous.equals(state) || last % 10 == 0) {
                m.record(p, "decision", fields("state", state, "hp", p.getHealth(), "targetHp", mob.getHealth(),
                    "distance", distance, "sight", sight, "crosshair", hit, "blocking", p.isBlocking(),
                    "x", p.getX(), "y", p.getY(), "z", p.getZ(),
                    "keys", want.stream().map(KeyMapping::getName).sorted().toList()));
                previous = state;
            }
        }
    }
}
