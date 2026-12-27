import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.EnumSet;
import java.util.zip.GZIPOutputStream;
import studio.embed.VfxClip;

public final class ClipCheck {
    private static void check(boolean test) {
        if (!test) throw new AssertionError("Unexpected clip data");
    }
    private static void bad(byte[] bytes) throws Exception {
        try {
            VfxClip.load(new ByteArrayInputStream(bytes));
            throw new AssertionError("Accepted invalid data");
        } catch (IOException expected) {
            // Input rejected at load time, before a draw callback can run.
        }
    }
    private static long fingerprint(VfxClip clip, double t) {
        long[] hash = {7};
        clip.draw(t, (track, mode, op, a) -> {
            hash[0] = hash[0] * 31 + track.id().hashCode() + op.ordinal() + mode.ordinal();
            for (int i = 0; i < op.floats; i++) hash[0] = hash[0] * 31 + Float.floatToIntBits(a[i]);
        });
        return hash[0];
    }
    public static void main(String[] args) throws Exception {
        var seen = EnumSet.noneOf(VfxClip.Op.class);
        for (String arg : args) {
            Path file = Path.of(arg);
            VfxClip clip = VfxClip.load(Files.newInputStream(file));
            int total = 0;
            int peak = 0;
            for (int i = 0; i < clip.frames(); i++) {
                int commands = clip.draw((double)i / clip.substeps, (track, mode, op, a) -> {
                    seen.add(op);
                    for (int j = 0; j < op.floats; j++) check(Float.isFinite(a[j]));
                });
                total += commands;
                peak = Math.max(peak, commands);
            }
            check(peak > 0);
            check(fingerprint(clip, -1) == fingerprint(clip, 0));
            check(fingerprint(clip, 1e7) == fingerprint(clip, clip.duration));
            if (arg.equals(args[0])) {
                check(clip.duration == 70 && clip.tracks.size() == 7 && clip.frames() == 141);
                long value = fingerprint(clip, 47);
                check(value != 7 && value != fingerprint(clip, 48));
                check(value == fingerprint(clip, 47.25));
                check(value != fingerprint(clip, 47.5));
                check(value == fingerprint(clip, 47));
                var markers = new ArrayList<VfxClip.Marker>();
                clip.crossed(-1, 63, markers::add);
                check(markers.isEmpty());
                clip.crossed(63, 71, markers::add);
                clip.crossed(71, 73, markers::add);
                clip.crossed(73, 68, markers::add);
                check(markers.size() == 1 && markers.getFirst().tick() == 70);
                byte[] data = Files.readAllBytes(file);
                bad(Arrays.copyOf(data, data.length / 2));
                data[data.length - 6] ^= 1;
                bad(data);
                var bytes = new ByteArrayOutputStream();
                try (var gzip = new GZIPOutputStream(bytes)) {
                    gzip.write(new byte[]{86, 70, 88, 49, 0, 7, 65});
                }
                bad(bytes.toByteArray());
            }
            System.out.printf("%s %d %d %d%n", clip.id, clip.frames(), total, peak);
        }
        System.out.println("Observed opcodes " + seen);
    }
}
