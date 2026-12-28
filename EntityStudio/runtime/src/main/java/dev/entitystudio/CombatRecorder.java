package dev.entitystudio;

import com.google.gson.Gson;
import java.util.*;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.Vec3;

/**
 * Optional in-memory recording for one skill instance and one reviewed volume.
 * The host chooses when to sample and how to store the returned JSON. No listeners,
 * game references or file writes. Use one instance per recording thread.
 */
public final class CombatRecorder {
    private final Map<String,Object> header = new LinkedHashMap<>();
    private final Map<String,List<Object>> rows = new LinkedHashMap<>();
    private final Map<String,List<Object>> targets = new LinkedHashMap<>();

    public CombatRecorder(String sourceId, String revision, String animation, String actor,
                          int cast, String dimension, long startGameTime) {
        header.put("format", "entitystudio.combat-trace-input/1");
        header.put("entity", sourceId);
        if (revision != null) header.put("revision", revision);
        header.put("animation", animation);
        header.put("actor", actor);
        header.put("cast", cast);
        header.put("dimension", dimension);
        header.put("startGameTime", startGameTime);
    }

    private static double[] xyz(Vec3 v) { return new double[]{v.x, v.y, v.z}; }

    public void markSynthetic() { header.put("synthetic", true); }

    private static void append(Map<String,List<Object>> groups, String key, Object value) {
        var list = groups.computeIfAbsent(key, unused -> new ArrayList<>());
        if (list.size() >= 12000) throw new IllegalStateException("Trace too long. Split the recording.");
        list.add(value);
    }

    /** Simulation time relative to cast start. Feet, aim and all points are in world blocks. */
    public void root(double tick, Vec3 feet, float bodyYaw, Vec3 aim) {
        Map<String,Object> row = new LinkedHashMap<>();
        row.put("tick", tick);
        row.put("position", xyz(feet));
        row.put("yaw", bodyYaw);
        if (aim != null) row.put("aim", xyz(aim));
        append(rows, "movement", row);
    }

    public void player(double tick, String player, AABB box) {
        append(targets, player, Map.of("tick", tick, "box", new double[]{
                box.minX, box.minY, box.minZ, box.maxX, box.maxY, box.maxZ}));
    }

    public void socket(double tick, String socket, Vec3 position) {
        append(rows, "sockets", Map.of("tick", tick, "socket", socket, "position", xyz(position)));
    }

    public void bone(double tick, String bone, Vec3 joint) {
        append(rows, "bones", Map.of("tick", tick, "bone", bone, "position", xyz(joint)));
    }

    public void vfx(double tick, String socket, Vec3 position, boolean follow) {
        append(rows, "vfx", Map.of("tick", tick, "socket", socket, "position", xyz(position), "follow", follow));
    }

    /** Call only with the actual server shape. Predicted warnings are not damage regions. */
    public void region(double tick, String volume, RigPose.Region r) {
        var a = r.anchor();
        var anchor = Map.of("position", xyz(a.position()), "right", xyz(a.right()),
                "up", xyz(a.up()), "forward", xyz(a.forward()));
        var shape = Map.of("kind", r.spec().kind(), "space", "world", "units", "block",
                "anchor", anchor, "shapePx", r.spec(), "path", r.path().stream().map(CombatRecorder::xyz).toList());
        append(rows, "server", Map.of("tick", tick, "volume", volume, "region", shape));
    }

    /** Pass null for unknown damage. A rejected attempt is distinct from a hit for zero damage. */
    public void hit(double tick, String player, String result, Double damage) {
        Map<String,Object> row = new LinkedHashMap<>();
        row.put("tick", tick);
        row.put("player", player);
        row.put("result", result);
        if (damage != null) row.put("damage", damage);
        append(rows, "hits", row);
    }

    public String json() {
        Map<String,Object> doc = new LinkedHashMap<>(header);
        doc.putAll(rows);
        if (!targets.isEmpty()) {
            doc.put("players", targets.entrySet().stream()
                    .map(e -> Map.of("id", e.getKey(), "movement", e.getValue())).toList());
        }
        return new Gson().toJson(doc);
    }
}
