package dev.blockstudio;

import com.mojang.logging.LogUtils;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Collection;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.gametest.framework.GameTestGenerator;
import net.minecraft.gametest.framework.GameTestHelper;
import net.minecraft.gametest.framework.TestFunction;
import net.minecraft.nbt.NbtAccounter;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.NbtUtils;
import net.minecraft.nbt.Tag;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.level.block.Rotation;
import net.minecraft.world.level.levelgen.NoiseGeneratorSettings;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.presets.WorldPresets;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;
import net.neoforged.neoforge.gametest.GameTestHolder;

/** All fixtures live only in the disposable GameTest server. */
@GameTestHolder("blockstudio")
public final class TemplateProbe {
    private static final long SEED = 771L;

    /** Use overworld noise & biome selection even though the GameTest world itself is flat.
     *  Generate a real structure start in memory. No writes to the candidate chunks. */
    private static Map<String, Object> checkGeneration(GameTestHelper test, ResourceLocation id) {
        var level = test.getLevel();
        var registry = level.registryAccess();
        var structures = registry.registryOrThrow(Registries.STRUCTURE);
        var pools = registry.registryOrThrow(Registries.TEMPLATE_POOL);
        var sets = registry.registryOrThrow(Registries.STRUCTURE_SET);
        test.assertTrue(structures.containsKey(id) && pools.containsKey(id) && sets.containsKey(id),
                "Worldgen data is incomplete for " + id);
        var structure = structures.get(id);
        var set = sets.get(id);
        test.assertTrue(set.structures().stream().anyMatch(s -> s.structure().value() == structure),
                "Structure set does not reference " + id);
        var placement = (RandomSpreadStructurePlacement) set.placement();
        var generator = WorldPresets.getNormalOverworld(registry).generator();
        var settings = registry.registryOrThrow(Registries.NOISE_SETTINGS).getHolderOrThrow(NoiseGeneratorSettings.OVERWORLD);
        var randomState = RandomState.create(settings.value(), registry.registryOrThrow(Registries.NOISE).asLookup(), SEED);
        for (int i = 0; i < 768; i++) {
            int x = ((i * 13) % 32 - 16) * placement.spacing();
            int z = (i / 32 - 12) * placement.spacing();
            var pos = placement.getPotentialStructureChunk(SEED, x, z);
            var start = structure.generate(registry, generator, generator.getBiomeSource(), randomState,
                    level.getStructureManager(), SEED, pos, 0, level, structure.biomes()::contains);
            if (start.isValid() && !start.getPieces().isEmpty()) {
                var box = start.getBoundingBox();
                LogUtils.getLogger().info("BlockStudio generated {} on seed {} chunk {} in {} attempts: {}",
                        id, SEED, pos, i+1, box);
                return Map.of("seed",SEED, "chunk",new int[]{pos.x,pos.z}, "pieces",start.getPieces().size(),
                        "bbox", new int[]{box.minX(),box.minY(),box.minZ(),box.maxX(),box.maxY(),box.maxZ()});
            }
        }
        test.fail("No structure start within the 768 sampled overworld candidates for " + id);
        return Map.of();
    }
    @GameTestGenerator
    public static Collection<TestFunction> orientations() {
        var sample = System.getProperty("blockstudio.sample");
        return Arrays.stream(Rotation.values()).map(rotation ->
            new TestFunction("blockstudio", "template_" + rotation.name().toLowerCase(Locale.ROOT),
                sample, rotation, SandboxSession.enabled() ? 72000 : 100, 1L, true, test -> verify(test, ResourceLocation.parse(sample)))
        ).toList();
    }

    private static void verify(GameTestHelper test, ResourceLocation sample) {
        var resource = sample.withPath(name -> "structure/" + name + ".nbt");
        try (var stream = test.getLevel().getServer().getResourceManager().open(resource)) {
            var nbt = NbtIo.readCompressed(stream, NbtAccounter.create(128L << 20));
            var palette = nbt.getList("palette", Tag.TAG_COMPOUND);
            var blocks = nbt.getList("blocks", Tag.TAG_COMPOUND);
            test.assertTrue(!palette.isEmpty() && !blocks.isEmpty(), "No single-palette structure data");
            int tested = 0;
            int entities = 0;
            var states = new java.util.ArrayList<net.minecraft.world.level.block.state.BlockState>();
            for (int i = 0; i < palette.size(); i++) {
                var entry = palette.getCompound(i);
                var parsed = NbtUtils.readBlockState(BuiltInRegistries.BLOCK.asLookup(), entry);
                var declared = entry.getCompound("Properties");
                var actual = NbtUtils.writeBlockState(parsed).getCompound("Properties");
                for (String field : declared.getAllKeys()) test.assertTrue(
                        declared.getString(field).equals(actual.getString(field)), "Invalid state " + entry);
                states.add(parsed.rotate(test.getTestRotation()));
            }
            for (int i = 0; i < blocks.size(); i++) {
                var block = blocks.getCompound(i);
                var state = palette.getCompound(block.getInt("state"));
                var id = ResourceLocation.parse(state.getString("Name"));
                test.assertTrue(BuiltInRegistries.BLOCK.containsKey(id), "Unknown block " + id);
                var xyz = block.getList("pos", Tag.TAG_INT);
                // Template Y=0 starts one block above the GameTest structure block.
                var pos = new BlockPos(xyz.getInt(0), xyz.getInt(1) + 1, xyz.getInt(2));
                var expected = BuiltInRegistries.BLOCK.get(id);
                if (expected.defaultBlockState().isAir()) continue; // e.g. flowing water
                test.assertBlockPresent(expected, pos);
                var rotated = states.get(block.getInt("state"));
                var placed = test.getBlockState(pos);
                for (var property : rotated.getProperties()) {
                    if (java.util.Set.of("axis", "facing", "rotation", "hinge", "half","orientation").contains(property.getName())) {
                        test.assertTrue(rotated.getValue(property).equals(placed.getValue(property)),
                                "Orientation mismatch for " + id + " at " + pos + ", got " + placed);
                    }
                }
                tested++;
                if (block.contains("nbt", Tag.TAG_COMPOUND)) {
                    var be = test.getBlockEntity(pos);
                    test.assertTrue(be != null, "Missing block entity at " + pos);
                    String type = block.getCompound("nbt").getString("id");
                    if (!type.isEmpty()) {
                        test.assertTrue(type.equals(BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(be.getType()).toString()),
                                "Wrong block entity at " + pos);
                    }
                    entities++;
                }
            }
            test.assertTrue(tested > 0, "Empty structure");
            Path dir = Path.of(System.getProperty("blockstudio.probeReport"));
            Files.createDirectories(dir);
            String rotation = test.getTestRotation().name();
            Map<String, Object> report = new TreeMap<>();
            report.put("id",sample.toString());
            report.put("rotation",rotation);
            report.put("blocks",tested);
            report.put("block_entities",entities);
            if (test.getTestRotation() == Rotation.NONE && Boolean.getBoolean("blockstudio.worldgen"))
                report.put("worldgen",checkGeneration(test,sample));
            if (test.getTestRotation() == Rotation.NONE && System.getProperty("blockstudio.upgrade") != null)
                report.put("upgraded",StructureUpgrade.convert(Path.of(System.getProperty("blockstudio.upgrade"))));
            Files.writeString(dir.resolve(rotation + ".json"), new com.google.gson.Gson().toJson(report));
            LogUtils.getLogger().info("BlockStudio verified {} {} ({} blocks, {} block entities)",
                    sample, test.getTestRotation(), tested, entities);
            if (SandboxSession.enabled() && test.getTestRotation() == Rotation.NONE)
                test.succeedWhen(() -> test.assertTrue(SandboxSession.finished(), "Session still running"));
            else test.succeed();
        } catch (IOException ex) {
            test.fail("Cannot read " + resource + " " + ex);
        }
    }
}
