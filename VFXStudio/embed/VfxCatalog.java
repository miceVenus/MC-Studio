package studio.embed;

import java.io.*;
import java.util.*;

/** Generated VFX1 index. The catalog and decoder also work in a plain Java 21 process. */
public final class VfxCatalog {
    public record Entry(String key, String id, int duration, int syncTick, int eventTicks, int substeps) {
        public String asset() {
            return "/assets/" + id.replace(":", "/vfx/") + ".vfxclip";
        }
        public EventClock timing(int ticks) {
            return EventClock.fit(duration, syncTick, ticks);
        }
        public EventClock timing() {
            return timing(eventTicks);
        }
    }

    public static final List<Entry> ENTRIES = List.of(
            __ENTRIES__);
    private static final Map<String, Entry> LOOKUP = index();
    public static final Entry DEFAULT = entry("__DEFAULT__");

    private static Map<String, Entry> index() {
        var result = new HashMap<String, Entry>();
        for (Entry e : ENTRIES) {
            for (String name : List.of(e.key(), e.id(), e.asset())) {
                if (result.put(name, e) != null) {
                    throw new IllegalStateException("Duplicate VFX name: " + name);
                }
            }
        }
        return Map.copyOf(result);
    }

    /** A host can route non-clip events to its own warning or combat handlers. */
    public static boolean contains(String name) {
        return name != null && LOOKUP.containsKey(name);
    }

    /** Only exported keys, resource IDs and exact classpath asset names are accepted. */
    public static Entry entry(String name) {
        Entry e = LOOKUP.get(Objects.requireNonNull(name));
        if (e == null) throw new IllegalArgumentException("Unknown VFX clip: " + name);
        return e;
    }

    private final Map<Entry, VfxClip> loaded = new HashMap<>();

    /** Load once per catalog on the client thread, even when using different names for the same clip. */
    public VfxClip load(String name) {
        return loaded.computeIfAbsent(entry(name), VfxCatalog::read);
    }

    public void preloadAll() {
        for (Entry e : ENTRIES) load(e.key());
    }

    private static VfxClip read(Entry e) {
        try {
            var stream = VfxCatalog.class.getResourceAsStream(e.asset());
            if (stream == null) throw new FileNotFoundException(e.asset());
            VfxClip clip = VfxClip.load(stream);
            if (!clip.id.equals(e.id()) || clip.duration != e.duration() || clip.substeps != e.substeps()) {
                throw new IOException("Clip metadata does not match the generated catalog");
            }
            return clip;
        } catch (IOException ex) {
            throw new UncheckedIOException("Cannot load VFX " + e.key() + " at " + e.asset(), ex);
        }
    }
}
