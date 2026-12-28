package studio.embed;

import java.io.IOException;
import java.io.InputStream;
import java.nio.BufferUnderflowException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.function.Consumer;
import java.util.zip.GZIPInputStream;

/**
 * Camera-independent VFX1 command stream. No game, package loader or rendering dependencies.
 * Coordinates are in the baked effect's local frame. The host supplies the root transform.
 */
public final class VfxClip {
    private static final int LIMIT = 64 * 1024 * 1024;
    private static final int MAGIC = 0x56465831;

    public enum Mode { SOLID, ALPHA, LIGHT }
    public enum Op {
        TRIANGLE(9), QUAD(12), BOX(6), TUBE(9), BILLBOARD(9), STRIP(7), DISTORT(4);

        public final int floats;
        Op(int parameters) { floats = parameters + 4; }
    }
    private static final Mode[] MODES = Mode.values();
    private static final Op[] OPS = Op.values();

    public record Track(String id, String kind, String binding) {}
    public record Marker(int tick, String id, String event) {}

    @FunctionalInterface
    public interface Sink {
        /** Reused scratch buffer. Read only the first op.floats values. RGBA comes first. */
        void emit(Track track, Mode mode, Op op, float[] values);
    }

    private final ByteBuffer data;
    private final int[] offsets;
    public final String id;
    public final int duration;
    public final int substeps;
    public final List<Track> tracks;
    public final List<String> bindings;
    public final List<Marker> markers;

    /** Takes ownership of the stream and closes it after loading. */
    public static VfxClip load(InputStream source) throws IOException {
        try (source; GZIPInputStream gzip = new GZIPInputStream(source)) {
            byte[] bytes = gzip.readNBytes(LIMIT + 1);
            require(bytes.length <= LIMIT, "expanded size exceeds 64 MiB");
            return new VfxClip(ByteBuffer.wrap(bytes));
        } catch (BufferUnderflowException error) {
            throw new IOException("Truncated VFX1 data", error);
        }
    }

    private static void require(boolean ok, String message) throws IOException {
        if (!ok) throw new IOException("Invalid VFX1 data: " + message);
    }

    private static String string(ByteBuffer input, boolean resource) throws IOException {
        int length = Short.toUnsignedInt(input.getShort());
        require(length > 0 && length <= (resource ? 120 : 64), "identifier length");
        byte[] bytes = new byte[length];
        input.get(bytes);
        String result = new String(bytes, StandardCharsets.US_ASCII);
        require(result.matches(resource
            ? "[a-z][a-z0-9_.-]*:[a-z0-9_-]+([/.][a-z0-9_-]+)*"
            : "[a-z][a-z0-9_.-]*"), "identifier");
        return result;
    }

    private VfxClip(ByteBuffer input) throws IOException {
        require(input.getInt() == MAGIC, "unknown format");
        id = string(input, true);
        duration = input.getInt();
        substeps = Byte.toUnsignedInt(input.get());
        require(duration > 0 && duration <= 20_000 && substeps >= 1 && substeps <= 8, "timing");
        int count = Byte.toUnsignedInt(input.get());
        require(count > 0 && count <= 96, "track count");
        var table = new ArrayList<Track>(count);
        var ids = new HashSet<String>();
        var events = new HashSet<String>();
        for (int i = 0; i < count; i++) {
            Track t = new Track(string(input, false), string(input, false), string(input, false));
            require(ids.add(t.id()), "duplicate track");
            table.add(t);
            if (t.kind().equals("event")) events.add(t.id());
        }
        tracks = List.copyOf(table);
        bindings = tracks.stream().map(Track::binding).distinct().toList();
        int n = input.getInt();
        require(n >= 0 && n <= events.size(), "marker count");
        var flags = new ArrayList<Marker>(n);
        int previous = -1;
        for (int i = 0; i < n; i++) {
            Marker m = new Marker(input.getInt(), string(input, false), string(input, false));
            require(m.tick() >= 0 && m.tick() >= previous && m.tick() <= duration, "marker time");
            require(events.remove(m.id()), "marker track");
            flags.add(m);
            previous = m.tick();
        }
        markers = List.copyOf(flags);
        int frames = input.getInt();
        require(frames == 1 + duration * substeps && frames <= 20_001, "frame count");
        offsets = new int[frames];
        for (int i = 0; i < frames; i++) {
            offsets[i] = input.position();
            int commands = input.getInt();
            require(commands >= 0 && commands <= input.remaining() / 35, "command count");
            for (int j = 0; j < commands; j++) {
                int track = Byte.toUnsignedInt(input.get());
                int mode = Byte.toUnsignedInt(input.get());
                int code = Byte.toUnsignedInt(input.get());
                require(track < count && !tracks.get(track).kind().equals("event"), "draw track");
                require(mode < MODES.length && code < OPS.length, "opcode");
                Op op = OPS[code];
                for (int k = 0; k < op.floats; k++) {
                    float value = input.getFloat();
                    require(Float.isFinite(value), "non-finite command");
                    if (op == Op.TUBE && k == 11) {
                        require(value >= 3 && value <= 512 && value == (int)value, "tube sides");
                    }
                }
            }
        }
        require(!input.hasRemaining(), "trailing data");
        data = input.rewind().asReadOnlyBuffer();
    }

    public int frames() { return offsets.length; }

    /** Independent, thread-safe seek. Time is in ticks. No callbacks for gameplay events. */
    public int draw(double tick, Sink sink) {
        if (!Double.isFinite(tick)) throw new IllegalArgumentException("Non-finite tick");
        double t = Math.max(0.0, Math.min(tick, duration));
        int index = (int)Math.floor(t * substeps + 1e-9);
        ByteBuffer buffer = data.duplicate().position(offsets[index]);
        int commands = buffer.getInt();
        float[] scratch = new float[16];
        for (int j = 0; j < commands; j++) {
            Track track = tracks.get(Byte.toUnsignedInt(buffer.get()));
            Mode mode = MODES[Byte.toUnsignedInt(buffer.get())];
            Op op = OPS[Byte.toUnsignedInt(buffer.get())];
            for (int k = 0; k < op.floats; k++) scratch[k] = buffer.getFloat();
            sink.emit(track, mode, op, scratch);
        }
        return commands;
    }

    /** Delivers markers crossed in (after, through]. Split looping playback at the seam. */
    public void crossed(double after, double through, Consumer<Marker> receive) {
        if (!Double.isFinite(after) || !Double.isFinite(through)) {
            throw new IllegalArgumentException("Non-finite interval");
        }
        for (Marker marker : markers) {
            if (marker.tick() > through) break;
            if (marker.tick() > after) receive.accept(marker);
        }
    }
}
