package dev.vfxstudio;

import dev.entitystudio.*;
import java.util.*;
import java.util.function.Consumer;
import net.minecraft.server.level.ServerLevel;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.FMLCommonSetupEvent;
import net.neoforged.fml.loading.FMLEnvironment;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.server.ServerStartedEvent;
import net.neoforged.neoforge.network.PacketDistributor;
import net.neoforged.neoforge.network.event.RegisterPayloadHandlersEvent;

@Mod(VfxStudio.ID)
public final class VfxStudio {
    public static final String ID="vfxstudio";
    public static final ReefPack PACK=new ReefPack();
    private static final Map<UUID,Signal> casts=new HashMap<>();
    private static String session=UUID.randomUUID().toString();
    private static volatile long localClock=Long.MIN_VALUE;
    public static long observedGameTime(long clientTime){
        long local=localClock;
        return local==Long.MIN_VALUE?clientTime:local;
    }
    private static Consumer<Signal> receive=s->{};
    public static String session(){return session;}
    public VfxStudio(IEventBus bus) {
        bus.addListener(VfxStudio::register);
        bus.addListener(VfxStudio::setup);
        bus.addListener(Observation::connect);
        if (FMLEnvironment.dist==Dist.CLIENT) receive=dev.vfxstudio.client.ClientEffects.install();
        NeoForge.EVENT_BUS.addListener(VfxStudio::started);
        NeoForge.EVENT_BUS.addListener(VfxStudio::clock);
        NeoForge.EVENT_BUS.addListener(VfxStudio::stopped);
        NeoForge.EVENT_BUS.addListener(VfxStudio::cue);
        NeoForge.EVENT_BUS.addListener(VfxStudio::interrupt);
    }
    private static void setup(FMLCommonSetupEvent e) {e.enqueueWork(PACK::checkEntity);}
    private static void register(RegisterPayloadHandlersEvent e) {
        e.registrar("1").playToClient(Signal.TYPE,Signal.CODEC,
            (signal,ctx)->ctx.enqueueWork(()->receive.accept(signal)));
    }
    private static void started(ServerStartedEvent e){
        localClock=Long.MIN_VALUE;
        session=System.getProperty("gamebridge.session",UUID.randomUUID().toString());
        casts.clear();Observation.reset();
    }
    // Integrated servers can pause independently of rendering. Only the clock is mirrored.
    private static void clock(net.neoforged.neoforge.event.tick.ServerTickEvent.Post e){
        if(!e.getServer().isDedicatedServer())localClock=e.getServer().overworld().getGameTime();
    }
    private static void stopped(net.neoforged.neoforge.event.server.ServerStoppedEvent e){
        localClock=Long.MIN_VALUE;casts.clear();
    }
    private static void cue(StudioCueEvent e){
        if(!e.cue().track().equals("fx")||!PACK.entity().equals(e.mob().def.id()))return;
        var rule=PACK.select(e.clip(),e.cue().id(),e.stage());
        if(rule==null||!rule.signal().equals(e.cue().action()))return;
        Signal packet=Signal.from(e,rule);
        if(packet.signal().equals("reef/clear"))casts.remove(packet.entityUUID());
        else casts.put(packet.entityUUID(),packet);
        PacketDistributor.sendToPlayersTrackingEntity(e.mob(),packet);
        Observation.sent(e.mob(),packet);
    }
    private static void interrupt(StudioInterruptEvent e){
        var current=casts.get(e.entityUUID());
        if(current==null||current.cast()!=e.cast()||!current.clip().equals(e.clip()))return;
        casts.remove(e.entityUUID());
        var packet=current.interruption(e);
        var server=net.neoforged.neoforge.server.ServerLifecycleHooks.getCurrentServer();
        if(server==null)return;
        for(ServerLevel level:server.getAllLevels()){
            if(!level.dimension().location().toString().equals(current.dimension()))continue;
            // Removed entities may already have left their tracker. Notify nearby observers.
            for(var player:level.players()){
                if(player.position().distanceToSqr(Signal.vector(current.position()))<=192*192)
                    PacketDistributor.sendToPlayer(player,packet);
            }
        }
        Observation.sent(null,packet);
    }
}
