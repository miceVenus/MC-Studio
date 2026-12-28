package dev.entitystudio;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Objects;
import java.util.OptionalDouble;
import java.util.function.BiPredicate;
import java.util.function.DoubleFunction;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;

/**
 * Pure world-space queries. The host owns cast identity, clocks, history, cooldowns and damage.
 * Both callbacks receive authored pose ticks. Do not advance the world from a callback.
 */
public final class CombatTrace {
    private static final double EPS = 1e-7;
    private CombatTrace() {}

    public enum Policy { LEGACY, CENTER, AABB, SWEPT, CUSTOM }

    /** LEGACY reproduces the fixed-root center test. Other policies use moving root history. */
    public static boolean test(RigPose end, String name, Policy policy, DoubleFunction<RigPose> poses,
                               DoubleFunction<AABB> victim, BiPredicate<RigPose.Region, AABB> custom) {
        Objects.requireNonNull(policy);
        var region = policy == Policy.LEGACY ? end.region(name) : end.region(name, Objects.requireNonNull(poses));
        if (region.isEmpty()) return false;
        var shape = region.get();
        AABB target = Objects.requireNonNull(victim.apply(end.tick()));
        return switch (policy) {
            case LEGACY, CENTER -> shape.contains(target.getCenter());
            case AABB -> intersects(shape, target);
            case CUSTOM -> Objects.requireNonNull(custom, "Missing host predicate").test(shape, target);
            case SWEPT -> {
                var spec = shape.spec();
                if (!"sweep".equals(spec.kind())) throw new IllegalArgumentException("Expected sweep");
                var path = shape.path();
                int n = path.size() - 1;
                double start = Math.max(spec.start() == null ? 0 : spec.start(), end.tick() - spec.history());
                AABB previous = n == 0 ? target : Objects.requireNonNull(victim.apply(start));
                boolean hit = false;
                for (int i = 0; i < n && !hit; i++) {
                    double t = start + (end.tick() - start) * (i + 1) / n;
                    AABB current = i + 1 == n ? target : Objects.requireNonNull(victim.apply(t));
                    hit = firstContact(path.get(i), path.get(i + 1), spec.radius() / 16., previous, current).isPresent();
                    previous = current;
                }
                yield n == 0 ? intersects(shape, target) : hit;
            }
        };
    }

    /** Earliest fraction in [0,1] for a moving sphere vs. a linearly changing player box.
     * Split discontinuities (teleports and stance changes) in the host before sampling.
     */
    public static OptionalDouble firstContact(Vec3 from, Vec3 to, double radius, AABB a, AABB b) {
        if (!Double.isFinite(radius) || radius < 0) throw new IllegalArgumentException("Invalid radius");
        double[] delta = offsets(from, a), slope = offsets(to, b), cuts = new double[8];
        int count = 2;
        cuts[1] = 1;
        for (int i = 0; i < 6; i++) {
            if (!Double.isFinite(delta[i]) || !Double.isFinite(slope[i]))
                throw new IllegalArgumentException("Non-finite trace");
            slope[i] -= delta[i];
            if (slope[i] == 0) continue;
            double t = -delta[i] / slope[i];
            if (t > 0 && t < 1) cuts[count++] = t;
        }
        Arrays.sort(cuts, 0, count);
        for (int k = 1; k < count; k++) {
            double lo = cuts[k-1], hi = cuts[k], mid = (lo + hi) * .5;
            if (lo == hi) continue;
            // Within a face interval the squared distance is A*t*t + 2*B*t + C.
            double aa = 0, bb = 0, cc = -radius * radius;
            for (int i = 0; i < 3; i++) {
                int j = delta[i] + slope[i] * mid < 0 ? i : i + 3;
                if (j >= 3 && delta[j] + slope[j] * mid <= 0) continue;
                double u = delta[j] + lo * slope[j], v = slope[j];
                aa += v * v;
                bb += u * v;
                cc += u * u;
            }
            if (cc <= 1e-13) return OptionalDouble.of(lo);
            double d = bb * bb - aa * cc;
            if (aa > 0 && bb < 0 && d >= -1e-13 * aa) {
                double t = cc / (-bb + Math.sqrt(Math.max(0, d)));
                if (t <= hi - lo + 1e-12) return OptionalDouble.of(Math.min(hi, lo + t));
            }
        }
        return OptionalDouble.empty();
    }

    private static double[] offsets(Vec3 v, AABB b) {
        return new double[]{v.x-b.minX, v.y-b.minY, v.z-b.minZ, v.x-b.maxX, v.y-b.maxY, v.z-b.maxZ};
    }

    /** Full box at one instant. For synchronized player motion use SWEPT or firstContact. */
    public static boolean intersects(RigPose.Region r, AABB box) {
        var p = r.anchor().position();
        var s = r.spec();
        double radius = s.radius() / 16.;
        return switch (s.kind()) {
            case "sphere" -> firstContact(p, p, radius, box, box).isPresent();
            case "ray", "capsule" -> firstContact(p, r.anchor().offsetPixels(0, 0, s.length()),
                    "ray".equals(s.kind()) ? 0 : radius, box, box).isPresent();
            case "sweep" -> {
                boolean found = firstContact(p, p, radius, box, box).isPresent();
                for (int i = 1; !found && i < r.path().size(); i++)
                    found = firstContact(r.path().get(i-1), r.path().get(i), radius, box, box).isPresent();
                yield found;
            }
            case "box" -> oriented(r, box);
            case "cylinder", "sector" -> roundZone(r, box);
            default -> throw new IllegalArgumentException("Unsupported region " + s.kind());
        };
    }

    private static boolean oriented(RigPose.Region region, AABB box) {
        var a = region.anchor();
        var s = region.spec().size();
        Vec3[] axes = {a.right(), a.up(), a.forward()};
        Vec3[] unit = {new Vec3(1,0,0), new Vec3(0,1,0), new Vec3(0,0,1)};
        var delta = box.getCenter().subtract(a.position());
        var normals = new ArrayList<Vec3>(15);
        normals.addAll(Arrays.asList(axes));
        normals.addAll(Arrays.asList(unit));
        for (Vec3 u : axes) for (Vec3 v : unit) normals.add(u.cross(v));
        for (var axis : normals) {
            if (axis.lengthSqr() < 1e-20) continue;
            double span = .5 * (Math.abs(axis.x) * box.getXsize() + Math.abs(axis.y) * box.getYsize()
                    + Math.abs(axis.z) * box.getZsize());
            for (int i = 0; i < 3; i++) span += Math.abs(axis.dot(axes[i])) * s[i] / 32.;
            if (Math.abs(delta.dot(axis)) > span + EPS * axis.length()) return false;
        }
        return true;
    }

    // Clip the AABB by the local height slab. Its projected edge set is contained
    // in the chords between the surviving vertices and the plane intersections.
    private static boolean roundZone(RigPose.Region region, AABB box) {
        var a = region.anchor();
        var s = region.spec();
        double h = s.height() / 32., radius = s.radius() / 16. + EPS;
        double angle = "cylinder".equals(s.kind()) ? Math.PI : Math.toRadians(s.angle()) * .5;
        Vec3 up = a.up().scale(h);
        if (firstContact(a.position().subtract(up), a.position().add(up), 0, box, box).isPresent()) return true;
        Vec3[] corners = new Vec3[8];
        for (int i = 0; i < 8; i++)
            corners[i] = a.local(new Vec3((i&1)==0 ? box.minX : box.maxX,
                    (i&2)==0 ? box.minY : box.maxY, (i&4)==0 ? box.minZ : box.maxZ));
        var points = new ArrayList<Vec3>();
        for (int i = 0; i < 8; i++) {
            Vec3 p = corners[i];
            if (Math.abs(p.y) <= h + EPS) points.add(p);
            for (int bit = 1; bit <= 4; bit *= 2) {
                if ((i & bit) != 0) continue;
                var q = corners[i | bit];
                for (double y : new double[]{-h, h})
                    if (Math.min(p.y, q.y) < y && y < Math.max(p.y, q.y))
                        points.add(p.lerp(q, (y-p.y)/(q.y-p.y)));
            }
        }
        for (int i = 0; i < points.size(); i++) {
            Vec3 p = points.get(i);
            if (inside(p, radius, angle)) return true;
            for (int j = 0; j < i; j++) {
                Vec3 d = points.get(j).subtract(p);
                double f = -(p.x*d.x + p.z*d.z) / Math.max(d.horizontalDistanceSqr(), 1e-16);
                if (inside(p.add(d.scale(Math.clamp(f,0,1))), radius, angle)) return true;
                if (angle >= Math.PI) continue;
                for (double edge : new double[]{-angle, angle}) {
                    double x = Math.sin(edge), z = Math.cos(edge), det = d.x*z - d.z*x;
                    if (Math.abs(det) <= 1e-12) continue;
                    double t = (p.z*x - p.x*z) / det, r = (p.z*d.x - p.x*d.z) / det;
                    if (t >= -EPS && t <= 1 + EPS && r >= -EPS && r <= radius) return true;
                }
            }
        }
        return false;
    }

    private static boolean inside(Vec3 p, double r, double angle) {
        return p.horizontalDistanceSqr() <= r*r && Math.abs(Math.atan2(p.x,p.z)) <= angle+1e-9;
    }
}
