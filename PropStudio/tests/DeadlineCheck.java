package check;

import java.util.HashMap;
import java.util.HashSet;
import java.util.function.Consumer;

// Only stand in for the game boundary. The generated deadline queue runs unchanged.
final class NeoForge {
    static final NeoForge EVENT_BUS = new NeoForge();
    static Consumer<LevelTickEvent.Post> tick;
    static Consumer<LevelEvent.Unload> stop;
    interface OnTick extends Consumer<LevelTickEvent.Post> {}
    interface OnUnload extends Consumer<LevelEvent.Unload> {}
    void addListener(OnTick cb) { tick = cb; }
    void addListener(OnUnload cb) { stop = cb; }
}
class LevelTickEvent { record Post(Object getLevel) {} }
class LevelEvent { record Unload(Object getLevel) {} }
record Pos(int chunk, int index) {}
record ChunkPos(int chunk) { ChunkPos(Pos p) { this(p.chunk()); } }

class ServerLevel {
    long now;
    int checks;
    final HashMap<Pos, FixtureData> data = new HashMap<>();
    final HashSet<Integer> missing = new HashSet<>();
    long getGameTime() { return now; }
    boolean hasChunkAt(Pos p) { checks++; return !missing.contains(p.chunk()); }
    FixtureData getBlockEntity(Pos p) {
        if (missing.contains(p.chunk())) throw new AssertionError("loaded an absent chunk");
        return data.get(p);
    }
    void tick(long t) {
        now = t;
        NeoForge.tick.accept(new LevelTickEvent.Post(this));
    }
    void unload() { NeoForge.stop.accept(new LevelEvent.Unload(this)); }
    int pending() { return MotionTimers.size(this); }
}
class FixtureData {
    final Pos pos;
    boolean removed;
    FixtureData(Pos pos) { this.pos = pos; }
    Pos getBlockPos() { return pos; }
    boolean isRemoved() { return removed; }
}
class Motion {
    static long next;
    final long instance = ++next;
    final FixtureData data;
    boolean loaded = true;
    Runnable action = () -> {};
    final class Track {
        final Motion owner = Motion.this;
        int index, count;
        long due;
        boolean moving = true;
        long due() { return due; }
        long wake() { return due; }
    }
    final Track track = new Track();
    Motion(ServerLevel l, int chunk, int id, long due) {
        data = new FixtureData(new Pos(chunk, id));
        l.data.put(data.pos, data);
        track.due = due;
        MotionTimers.schedule(l, track);
    }
    void detach(ServerLevel level) {
        loaded = false;
        data.removed = true;
        MotionTimers.cancel(level, track);
    }
    void settle(ServerLevel l, Track t, boolean silent) {
        assert loaded && !data.removed && t.moving && t.due() <= l.now;
        assert l.data.get(data.pos) == data;
        MotionTimers.cancel(l, t);
        t.moving = false;
        t.count++;
        action.run();
    }
}

public class DeadlineCheck {
    public static void main(String[] args) {
        MotionTimers.install();
        var s = new ServerLevel();
        var other = new ServerLevel();
        var a = new Motion(s, -2, 0, 14);
        var b = new Motion(s, 2, 0, 14);
        var c = new Motion(other, -2, 0, 14);
        s.tick(13);
        assert s.checks == 0;
        s.missing.add(-2);
        s.tick(14);
        assert b.track.count == 1 && a.track.count == 0;
        assert s.pending() == 1 : "lost the surviving instance";
        s.tick(15);
        s.missing.clear();
        s.tick(16);
        s.tick(17);
        assert a.track.count == 1 && a.track.due() == 14 && s.pending() == 0;
        assert other.pending() == 1 && c.track.count == 0;
        other.tick(14);
        assert c.track.count == 1;

        // Real unload, explicit cancellation, and replacement without a matching identity.
        var old = new Motion(s, 3, 0, 20);
        var stale = new Motion(s, 3, 1, 20);
        s.missing.add(3);
        s.tick(20);
        old.detach(s);
        assert s.pending() == 1;
        s.missing.clear();
        var fresh = new Motion(s, 3, 0, 22);
        var second = new Motion(s, 3, 1, 23);
        s.tick(21);
        assert s.pending() == 2 && old.track.count == 0 && stale.track.count == 0;
        s.tick(22);
        assert fresh.track.count == 1 && second.track.count == 0;
        s.tick(23);
        assert second.track.count == 1 && s.pending() == 0;

        // A settle callback may cancel a parked sibling in the same tick.
        var parked = new Motion(s, 4, 0, 24);
        var live = new Motion(s, 5, 0, 24);
        live.action = () -> parked.detach(s);
        s.missing.add(4);
        s.tick(24);
        assert live.track.count == 1 && s.pending() == 0;
        s.missing.clear();
        s.tick(25);
        assert parked.track.count == 0;

        // Keep the original deadline across a second loss, then cancel a resumed sibling.
        var first = new Motion(s, 3, 0, 30);
        var later = new Motion(s, 3, 1, 31);
        first.action = () -> later.detach(s);
        s.missing.add(3);
        s.tick(30);
        s.tick(31);
        s.missing.clear();
        s.tick(32);
        assert first.track.count == 1 && later.track.count == 0 && s.pending() == 0;

        int chunks = 32, perChunk = 128, ticks = 1200;
        var many = new Motion[chunks * perChunk];
        for (int i = 0; i < many.length; ++i) {
            s.missing.add(i / perChunk);
            many[i] = new Motion(s, i / perChunk, i, 40);
        }
        s.tick(40);
        assert s.pending() == many.length;
        s.checks = 0;
        for (int i = 0; i < ticks; i++) s.tick(41 + i);
        assert s.checks == ticks * chunks : "retries must scale with chunks";
        System.out.println("deferred=" + many.length + " ticks=" + ticks + " probes=" + s.checks);
        s.missing.clear();
        s.tick(5000);
        assert s.pending() == 0;
        for (var m : many) assert m.track.count == 1;

        s.missing.add(7);
        new Motion(s, 7, 0, 5000);
        new Motion(s, 9, 0, 6000);
        s.tick(5001);
        assert s.pending() == 2;
        s.unload();
        assert s.pending() == 0;
        s.tick(7000);
        other.unload();
    }
}
