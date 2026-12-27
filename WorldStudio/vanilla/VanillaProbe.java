import com.google.gson.Gson;
import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import net.minecraft.SharedConstants;
import net.minecraft.core.QuartPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.dimension.LevelStem;
import net.minecraft.world.level.levelgen.DensityFunction;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.presets.WorldPresets;

/**
 * Read vanilla base columns using a local Mojang-named 1.21.1 development jar.
 * No loader, client, server, level directory, custom registries or world saves.
 * The column stage omits later surface rules, features, carvers and structures.
 */
public final class VanillaProbe {
    private static final class Grid {
        final String format = "studio-grid/1", source = "vanilla-1.21.1-base";
        String dimension, seed;
        int x0, z0, size, step, minY, maxY, sea, noiseY;
        final List<String> biomes = new ArrayList<>(), blocks = new ArrayList<>();
        final List<int[]> columns = new ArrayList<>();
        final Map<String, int[]> noise = new LinkedHashMap<>();
        int[] biome;
    }

    private static int id(List<String> names, String name) {
        int index = names.indexOf(name);
        if (index >= 0) return index;
        names.add(name);
        return names.size() - 1;
    }

    public static void main(String[] args) throws IOException {
        if (args.length < 8 || args.length > 9)
            throw new IllegalArgumentException("dim seed centerX centerZ size step noiseY output [count]");
        int count = args.length == 9 ? Integer.parseInt(args[8]) : 1;
        if (count < 1 || count > 500) throw new IllegalArgumentException("count");
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var registry = VanillaRegistries.createLookup();
        for (int index = 0; index < count; ++index) {
            long seed = Long.parseLong(args[1]) + index;
            Path path = Path.of(args[7]);
            if (count != 1) path = path.resolve("seed-" + seed + ".grid.json");
            sample(args, registry, seed, path);
        }
    }

    private static void sample(String[] args, net.minecraft.core.HolderLookup.Provider registry,
            long seed, Path path) throws IOException {
        Grid data = new Grid();
        data.dimension = args[0];
        data.seed = Long.toString(seed);
        int size = data.size = Integer.parseInt(args[4]);
        int step = data.step = Integer.parseInt(args[5]);
        if (size < 4 || size > 512 || step < 1 || step > 4096) throw new IllegalArgumentException("grid bounds");
        data.x0 = Math.subtractExact(Integer.parseInt(args[2]), size / 2 * step);
        data.z0 = Math.subtractExact(Integer.parseInt(args[3]), size / 2 * step);
        data.noiseY = Integer.parseInt(args[6]);

        var dim = switch (data.dimension) {
            case "minecraft:overworld" -> LevelStem.OVERWORLD;
            case "minecraft:the_nether" -> LevelStem.NETHER;
            case "minecraft:the_end" -> LevelStem.END;
            default -> throw new IllegalArgumentException("vanilla dimensions only");
        };
        var preset = registry.lookupOrThrow(Registries.WORLD_PRESET).getOrThrow(WorldPresets.NORMAL).value();
        var stem = preset.createWorldDimensions().get(dim).orElseThrow();
        var gen = (NoiseBasedChunkGenerator)stem.generator();
        var state = RandomState.create(gen.generatorSettings().value(), registry.lookupOrThrow(Registries.NOISE), seed);
        var source = gen.getBiomeSource();
        data.minY = gen.getMinY();
        data.maxY = data.minY + gen.getGenDepth();
        if (data.noiseY < data.minY || data.noiseY >= data.maxY) throw new IllegalArgumentException("outside vertical range");
        var limit = LevelHeightAccessor.create(data.minY, gen.getGenDepth());
        data.sea = gen.getSeaLevel();
        var router = state.router();
        Map<String, DensityFunction> layers = new LinkedHashMap<>();
        layers.put("continent", router.continents());
        layers.put("erosion", router.erosion());
        layers.put("ridge", router.ridges());
        layers.put("temperature", router.temperature());
        layers.put("moisture", router.vegetation());
        layers.put("density", router.finalDensity());
        for (String key : layers.keySet()) data.noise.put(key, new int[size * size]);
        data.biome = new int[size * size];
        for (int i = 0; i < size * size; ++i) {
            int x = data.x0 + (i % size) * step;
            int z = data.z0 + (i / size) * step;
            var column = gen.getBaseColumn(x, z, limit, state);
            // Pairs of [inclusive top, material index], ascending from minY.
            int[] runs = new int[gen.getGenDepth() * 2];
            int count = 0, last = -1;
            for (int y = data.minY; y < data.maxY; ++y) {
                var block = column.getBlock(y);
                int material = id(data.blocks, BuiltInRegistries.BLOCK.getKey(block.getBlock()).toString());
                if (material != last) {
                    runs[count++] = y;
                    runs[count++] = last = material;
                } else runs[count - 2] = y;
            }
            data.columns.add(Arrays.copyOf(runs, count));
            var biome = source.getNoiseBiome(QuartPos.fromBlock(x), QuartPos.fromBlock(data.noiseY),
                QuartPos.fromBlock(z), state.sampler());
            data.biome[i] = id(data.biomes, biome.unwrapKey().orElseThrow().location().toString());
            var point = new DensityFunction.SinglePointContext(x, data.noiseY, z);
            for (var item : layers.entrySet()) {
                data.noise.get(item.getKey())[i] = (int)Math.round(item.getValue().compute(point) * 10000);
            }
        }
        try (BufferedWriter out = Files.newBufferedWriter(path, java.nio.file.StandardOpenOption.CREATE_NEW)) {
            new Gson().toJson(data, out);
        }
    }
}
