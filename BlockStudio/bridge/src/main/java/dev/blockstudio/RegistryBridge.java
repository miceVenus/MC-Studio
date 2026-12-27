package dev.blockstudio;

import com.google.gson.GsonBuilder;
import com.mojang.logging.LogUtils;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.List;
import java.util.ArrayList;
import java.util.Map;
import java.util.TreeMap;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.level.EmptyBlockGetter;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.Property;
import net.minecraft.world.level.material.MapColor;
import net.minecraft.world.phys.AABB;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.ModList;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.FMLLoadCompleteEvent;
import org.slf4j.Logger;

/** An opt-in, read-only view of a running modpack. No networking or world access. */
@Mod("blockstudio")
public final class RegistryBridge {
    private static final Logger LOG = LogUtils.getLogger();

    public RegistryBridge(IEventBus bus) {
        bus.addListener(this::loaded);
        if (SandboxSession.enabled()) {
            SandboxSession.register();
            if (net.neoforged.fml.loading.FMLEnvironment.dist.isClient()) SandboxClient.register();
        }
    }

    private void loaded(FMLLoadCompleteEvent event) {
        String output = System.getProperty("blockstudio.catalog", "");
        if (!output.isBlank()) event.enqueueWork(() -> {
            try {
                export(Path.of(output).toAbsolutePath().normalize());
            } catch (IOException | RuntimeException error) {
                LOG.error("BlockStudio could not write the catalogue", error);
            }
        });
    }

    private static <T extends Comparable<T>> List<String> options(Property<T> property) {
        return property.getPossibleValues().stream().map(property::getName).sorted().toList();
    }

    private static <T extends Comparable<T>> String value(BlockState state, Property<T> property) {
        return property.getName(state.getValue(property));
    }

    private static double[] box(AABB b) {
        // Several vanilla shapes (e.g. chains) use half-sixteenths. Mods can use any precision.
        return new double[]{b.minX*16, b.minY*16, b.minZ*16, b.maxX*16, b.maxY*16, b.maxZ*16};
    }

    private static Map<String,Object> physical(BlockState state) {
        var info = new TreeMap<String,Object>();
        var empty = EmptyBlockGetter.INSTANCE;
        var pos = BlockPos.ZERO;
        var collision = state.getCollisionShape(empty, pos);
        info.put("light", state.getLightEmission(empty, pos));
        info.put("solid", state.isCollisionShapeFullBlock(empty, pos));
        info.put("passable", collision.isEmpty());
        var boxes = collision.toAabbs();
        if (boxes.size() <= 128)
            info.put("collision", boxes.stream().map(RegistryBridge::box).map(b -> java.util.Arrays.stream(b).boxed().toList()).toList());
        var outline = state.getShape(empty, pos).toAabbs();
        if (outline.size() <= 64)
            info.put("boxes", outline.stream().map(RegistryBridge::box).map(b -> java.util.Arrays.stream(b).boxed().toList()).toList());
        return info;
    }

    private static Map<String, Object> describe(Block block) {
        BlockState state = block.defaultBlockState();
        var info = new TreeMap<String, Object>();
        var properties = new TreeMap<String, List<String>>();
        var defaults = new TreeMap<String, String>();
        for (var property : state.getProperties()) {
            properties.put(property.getName(), options(property));
            defaults.put(property.getName(), value(state, property));
        }
        info.put("properties", properties);
        info.put("default", defaults);
        info.put("translation", block.getDescriptionId());
        info.put("entity", state.hasBlockEntity());
        // Dynamic mod blocks may require a loaded chunk or a player. The registry data
        // above stays authoritative even when their default appearance is unavailable.
        try {
            var empty = EmptyBlockGetter.INSTANCE;
            var pos = BlockPos.ZERO;
            var color = state.getMapColor(empty, pos);
            if (color != MapColor.NONE) info.put("color", "#%06x".formatted(color.col & 0xffffff));
            var base = physical(state);
            info.putAll(base);
            var states = block.getStateDefinition().getPossibleStates();
            if (states.size() > 2048) {
                info.put("dynamic", true);
            } else if (states.size() > 1) {
                // Store repeated collision / light variants once. Keys follow sorted property order.
                var variants = new ArrayList<Map<String,Object>>();
                var lookup = new TreeMap<String,Integer>();
                for (var variant : states) {
                    if (variant == state) continue;
                    var fields = physical(variant);
                    fields.entrySet().removeIf(e -> e.getValue().equals(base.get(e.getKey())));
                    if (fields.isEmpty()) continue;
                    int index = variants.indexOf(fields);
                    if (index == -1) {
                        index = variants.size();
                        variants.add(fields);
                    }
                    var props = new TreeMap<String,String>();
                    for (var property : variant.getProperties()) props.put(property.getName(),value(variant,property));
                    lookup.put(String.join(",",props.values()),index);
                }
                if (!variants.isEmpty()) {
                    info.put("variants", variants);
                    info.put("lookup", lookup);
                }
            }
        } catch (RuntimeException | LinkageError ex) {
            info.put("dynamic", true);
        }
        return info;
    }

    private static void export(Path target) throws IOException {
        var mods = new TreeMap<String, String>();
        ModList.get().getMods().forEach(m -> mods.put(m.getModId(), m.getVersion().toString()));
        var blocks = new TreeMap<String, Object>();
        var registry = BuiltInRegistries.BLOCK;
        for (Block b : registry) blocks.put(registry.getKey(b).toString(), describe(b));
        var version = SharedConstants.getCurrentVersion();
        var report = new TreeMap<String, Object>();
        report.put("format", "blockstudio.catalog/1");
        report.put("game", version.getName());
        report.put("shape_format","sixteenths-f64");
        report.put("data_version", version.getDataVersion().getVersion());
        report.put("mods", mods);
        report.put("blocks", blocks);
        Files.createDirectories(target.getParent());
        Path temp = Files.createTempFile(target.getParent(), "registry-", ".tmp");
        try {
            try (var writer = Files.newBufferedWriter(temp, StandardCharsets.UTF_8)) {
                new GsonBuilder().disableHtmlEscaping().create().toJson(report, writer);
            }
            Files.move(temp, target, StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(temp);
        }
        LOG.info("BlockStudio exported {} blocks to {}", blocks.size(), target);
    }
}
