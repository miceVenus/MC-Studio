package dev.blockstudio;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import net.minecraft.SharedConstants;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.util.datafix.DataFixTypes;
import net.minecraft.util.datafix.DataFixers;

/** Runs only over the flat, numbered temporary batch created by the Python adapter. */
final class StructureUpgrade {
    private StructureUpgrade() {}

    static int convert(Path root) throws IOException {
        var target = root.resolve("fixed");
        Files.createDirectory(target);
        int latest = SharedConstants.getCurrentVersion().getDataVersion().getVersion();
        int count = 0;
        try (var list = Files.newDirectoryStream(root, "*.nbt")) {
            for (var path : list) {
                String filename = path.getFileName().toString();
                if (!filename.matches("[0-9]+\\.nbt") || !Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS)) continue;
                var input = NbtIo.readCompressed(path, NbtAccounter.create(128L << 20));
                int version = input.getInt("DataVersion");
                if (version <= 0 || version > latest) throw new IOException("Unknown data version " + version);
                var updated = DataFixTypes.STRUCTURE.updateToCurrentVersion(DataFixers.getDataFixer(), input, version);
                updated.putInt("DataVersion", latest);
                NbtIo.writeCompressed(updated, target.resolve(filename));
                count++;
            }
        }
        return count;
    }
}
