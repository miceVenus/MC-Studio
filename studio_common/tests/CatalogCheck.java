import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import test.fx.VfxCatalog;

/** Exercise generated code and packaged resources without a Minecraft client. */
public final class CatalogCheck {
    public static void main(String[] args) throws Exception {
        assert VfxCatalog.ENTRIES.size() == 2;
        assert VfxCatalog.DEFAULT.key().equals("gate");
        assert VfxCatalog.contains("test:boss/bloom");
        assert !VfxCatalog.contains("unknown");
        var catalog = new VfxCatalog();
        var bloom = catalog.load("bloom");
        assert bloom == catalog.load("test:boss/bloom");
        assert bloom == catalog.load("/assets/test/vfx/boss/bloom.vfxclip");
        var info = VfxCatalog.entry(bloom.id);
        assert info.timing().source(40) == 45;
        assert info.timing(12).source(12) == 45;
        assert bloom.substeps == 1 && bloom.duration == 70;
        catalog.preloadAll();
        assert catalog.load("gate").substeps == 2;
        try {
            catalog.load("missing");
            throw new AssertionError("Unexpected fallback to the default clip");
        } catch (IllegalArgumentException expected) {
            assert expected.getMessage().contains("missing");
        }

        // A fresh catalog can load the default even with a stale secondary resource.
        var root = Path.of(args[0]);
        Files.copy(root.resolve(VfxCatalog.DEFAULT.asset().substring(1)),
                root.resolve(info.asset().substring(1)), StandardCopyOption.REPLACE_EXISTING);
        assert catalog.load("bloom") == bloom;
        var fresh = new VfxCatalog();
        assert fresh.load("gate").id.equals("test:gate");
        try {
            fresh.preloadAll();
            throw new AssertionError("Accepted the wrong clip under a valid path");
        } catch (UncheckedIOException expected) {
            assert expected.getMessage().contains("bloom");
        }
    }
}
