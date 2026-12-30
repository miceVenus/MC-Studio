package dev.battlestudio;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.util.List;
import java.util.UUID;
import java.util.function.*;
import net.minecraft.client.Minecraft;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.*;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.GameType;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.InterModComms;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.entity.living.LivingEntityUseItemEvent;
import net.neoforged.neoforge.event.tick.ServerTickEvent;

/** Only an isolated GameBridge integrated server can arm the local controller. */
@Mod("battlestudio")
public final class CombatLab {
    private static final Gson JSON = new Gson();
    private BiConsumer<Entity, JsonObject> sink;
    private volatile Match match;
    private GeometryProbe.Watch probe;
    private final Pilot pilot = new Pilot();

    public CombatLab(IEventBus bus) {
        if (System.getProperty("gamebridge.session") == null) return;
        bus.addListener(this::connect);
        var events = NeoForge.EVENT_BUS;
        events.addListener(EventPriority.HIGHEST, this::before);
        events.addListener(EventPriority.HIGHEST, this::after);
        events.addListener(this::consume);
        events.addListener((ClientTickEvent.Pre event) -> pilot.tick(match));
    }

    static JsonObject fields(Object... pairs) {
        var row = new JsonObject();
        for (int i = 0; i < pairs.length; i += 2)
            row.add((String)pairs[i], JSON.toJsonTree(pairs[i + 1]));
        return row;
    }

    private void connect(InterModEnqueueEvent event) {
        Function<BiConsumer<Entity, JsonObject>, BiFunction<Entity, JsonObject, JsonObject>> server =
            listener -> { sink = listener; return this::request; };
        Function<BiConsumer<Entity, JsonObject>, BiFunction<Entity, JsonObject, JsonObject>> client =
            listener -> (subject, args) -> {
                if (!"release".equals(args.get("action").getAsString()))
                    throw new IllegalArgumentException("Expected release");
                pilot.release();
                return fields("released", true);
            };
        InterModComms.sendTo("gamebridge", "lab.v1", () -> server);
        InterModComms.sendTo("gamebridge", "lab.client.v1", () -> client);
        InterModComms.sendTo("gamebridge", "lab.capabilities.v1", () -> fields(
            "version", 1, "actions", List.of("start", "warn", "stop", "release", "probe", "watchRay"), "spaces", List.of("world")));
    }

    private JsonObject request(Entity subject, JsonObject args) {
        var server = subject.getServer();
        if (!(subject instanceof ServerPlayer p) || server == null || server.isDedicatedServer()
            || server.isPublished() || !server.isSingleplayerOwner(p.getGameProfile())
            || !server.getWorldData().getLevelName().startsWith("GB_"))
            throw new IllegalStateException("Expected private GameBridge observer");
        String command = args.get("action").getAsString();
        if ("probe".equals(command) || "watchRay".equals(command)) {
            if (match != null || !server.tickRateManager().isFrozen())
                throw new IllegalStateException("Probe an idle, frozen lab");
            if ("watchRay".equals(command)) {
                probe = new GeometryProbe.Watch(p, args);
                return fields("startGameTime", probe.start);
            }
            return GeometryProbe.sample(p, args);
        }
        if ("start".equals(command)) {
            if (match != null || !server.tickRateManager().isFrozen()
                || p.gameMode.getGameModeForPlayer() != GameType.SURVIVAL || !p.isAlive())
                throw new IllegalStateException("Start in a frozen lab with a living survival player");
            var entity = p.serverLevel().getEntity(UUID.fromString(args.get("targetUuid").getAsString()));
            if (!(entity instanceof LivingEntity mob) || entity instanceof Player || !mob.isAlive())
                throw new IllegalArgumentException("Expected a living non-player target");
            var m = new Match(p, mob, args.getAsJsonObject("config"), sink);
            m.record(p, "begin", fields("config", m.config, "targetHp", mob.getHealth(), "hp", p.getHealth()));
            match = m;
            return fields("uuid", m.uuid, "hp", mob.getHealth(), "playerHp", p.getHealth());
        }
        var m = match;
        if (m == null || p != m.player) throw new IllegalStateException("No matching fight");
        if ("warn".equals(command)) {
            m.cue = args.get("signal").getAsString();
            return fields("tick", m.tick);
        }
        if (!"stop".equals(command)) throw new IllegalArgumentException("Unknown bot action");
        m.end("interrupted");
        match = null;
        return m.summary();
    }

    private void before(ServerTickEvent.Pre event) {
        var m = match;
        if (m != null && m.outcome == null && m.player.getServer() == event.getServer()
                && !event.getServer().tickRateManager().isFrozen())
            m.tick = (int)(m.level.getGameTime() - m.startTime) + 1;
    }

    private void after(ServerTickEvent.Post event) {
        if (probe != null && !probe.update(event.getServer(), sink)) probe = null;
        var m = match;
        if (m == null || m.outcome != null || m.player.getServer() != event.getServer()) return;
        m.tick = (int)(m.level.getGameTime() - m.startTime);
        var target = m.target;
        boolean dead = target.isDeadOrDying() || target.getRemovalReason() == Entity.RemovalReason.KILLED;
        if (!m.player.isAlive()) m.end(dead ? "mutual" : "loss");
        else if (m.player.level() != m.level || m.target.level() != m.level) m.end("dimension_changed");
        else if (dead) m.end("win");
        else if (target.isRemoved() || target.level().getEntity(m.networkId) != target) m.end("target_lost");
        else if (event.getServer().isPublished() || m.player.gameMode.getGameModeForPlayer() != GameType.SURVIVAL)
            m.end("session_changed");
        else if (m.error != null) m.end(m.error);
        else if (m.tick >= m.timeout) m.end("timeout");
    }

    private void consume(LivingEntityUseItemEvent.Finish event) {
        var m = match;
        if (m != null && m.outcome == null && event.getEntity() == m.player
            && event.getItem().getFoodProperties(m.player) != null) {
            m.meals++;
            m.record(m.player, "meal", fields("meals", m.meals, "item", event.getItem().getItem().toString()));
        }
    }

    // The client uses the IDs, immutable config and clock, never the server entity references.
    final class Match {
        final ServerPlayer player;
        final LivingEntity target;
        final net.minecraft.world.level.Level level;
        final int networkId, timeout;
        final long startTime;
        final UUID uuid, owner;
        final JsonObject config;
        final BiConsumer<Entity, JsonObject> sink;
        volatile int tick, meals, decisions, swings, shots, dodges, guards, covers, warnings;
        volatile int blocking, covered;
        volatile String outcome, error, cue;

        Match(ServerPlayer p, LivingEntity mob, JsonObject config, BiConsumer<Entity, JsonObject> sink) {
            this.player = p;
            target = mob;
            level = p.level();
            startTime = level.getGameTime();
            networkId = mob.getId();
            uuid = mob.getUUID();
            owner = p.getUUID();
            this.config = config.deepCopy();
            timeout = config.get("timeout").getAsInt();
            if (timeout < 1 || timeout > 36000) throw new IllegalArgumentException("Invalid bot duration");
            this.sink = sink;
        }

        void record(Entity source, String event, JsonObject data) {
            data.addProperty("event", source.level().isClientSide ? event : "battlestudio." + event);
            data.addProperty("botTick", tick);
            data.addProperty("targetUUID", uuid.toString());
            sink.accept(source, data);
        }

        void end(String reason) {
            if (outcome != null) return;
            outcome = reason;
            record(player, "end", summary());
            Minecraft.getInstance().execute(() -> pilot.finish(this));
        }

        JsonObject summary() {
            return fields("style", config.get("style"), "name", config.get("name"),
                "outcome", outcome, "ticks", tick, "targetUUID", uuid.toString(),
                "hp", player.getHealth(), "targetHp", target.getHealth(), "foodConsumed", meals,
                "decisions", decisions, "meleeClicks", swings, "bowReleases", shots,
                "warnings", warnings, "dodges", dodges, "guards", guards, "coverRuns", covers,
                "coveredDecisions", covered, "blockingDecisions", blocking);
        }
    }
}
