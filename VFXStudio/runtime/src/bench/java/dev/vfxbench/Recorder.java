package dev.vfxbench;

import com.google.gson.*;
import com.mojang.blaze3d.platform.GlUtil;
import dev.vfxstudio.VfxStudio;
import java.lang.management.ManagementFactory;
import java.util.*;
import java.util.function.*;
import net.minecraft.client.Minecraft;
import net.minecraft.world.entity.Entity;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.*;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;
import net.neoforged.neoforge.client.event.RenderFrameEvent;
import net.neoforged.neoforge.common.NeoForge;

/** Client only. Outside-window commands keep JSON, file I/O and screenshots out of the timer. */
@Mod("vfxbench")
public final class Recorder {
    private static final Gson JSON=new Gson();
    private static final long[] frame=new long[65536], tick=new long[65536];
    private static int size;
    private static long worlds;
    private static boolean recording;
    private static long startGC;
    private static long collections(){
        return ManagementFactory.getGarbageCollectorMXBeans().stream().mapToLong(b->Math.max(0,b.getCollectionCount())).sum();
    }
    public Recorder(IEventBus bus) {
        if (System.getProperty("gamebridge.session")==null) return;
        bus.addListener(Recorder::connect);
        NeoForge.EVENT_BUS.addListener(Recorder::frame);
        NeoForge.EVENT_BUS.addListener(Recorder::world);
    }
    private static void world(net.neoforged.neoforge.client.event.RenderLevelStageEvent event){
        if(recording && event.getStage()==net.neoforged.neoforge.client.event.RenderLevelStageEvent.Stage.AFTER_PARTICLES)worlds++;
    }
    private static void connect(InterModEnqueueEvent e) {
        Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>> hook=callback->Recorder::command;
        InterModComms.sendTo("gamebridge","lab.client.v1",()->hook);
    }
    private static void frame(RenderFrameEvent.Pre event) {
        if(!recording || size>=frame.length)return;
        var world=Minecraft.getInstance().level;
        if(world==null)return;
        frame[size]=System.nanoTime();
        tick[size++]=VfxStudio.observedGameTime(world.getGameTime());
    }
    private static JsonObject command(Entity subject, JsonObject args) {
        Minecraft mc=Minecraft.getInstance();
        var out=new JsonObject();
        switch(args.get("action").getAsString()){
            case "configure" -> {
                mc.options.enableVsync().set(false);
                mc.options.framerateLimit().set(260);
                mc.getWindow().setFramerateLimit(260);
                out.addProperty("renderer",GlUtil.getRenderer());
                out.addProperty("driver",GlUtil.getOpenGLVersion());
                out.addProperty("width",mc.getWindow().getWidth());
                out.addProperty("height",mc.getWindow().getHeight());
                out.addProperty("vsync",mc.options.enableVsync().get());
                out.addProperty("fpsSetting",mc.options.framerateLimit().get());
                out.addProperty("photon",ModList.get().isLoaded("photon"));
            }
            case "arm" -> {
                startGC=collections();size=0;worlds=0;recording=true;
                out.addProperty("zero",VfxStudio.observedGameTime(mc.level.getGameTime()));
            }
            case "stop" -> {
                recording=false;
                out.addProperty("collections",collections()-startGC);
                out.addProperty("overflow",size==frame.length);
                out.addProperty("levelRenders",worlds);
                out.add("frameNs",JSON.toJsonTree(Arrays.copyOf(frame,size)));
                out.add("gameTick",JSON.toJsonTree(Arrays.copyOf(tick,size)));
            }
            case "schema", "verify" -> {
                if(!ModList.get().isLoaded("photon"))throw new IllegalStateException("Missing Photon");
                return NativeCheck.run(args,mc);
            }
            default -> throw new IllegalArgumentException("Unknown recorder action");
        }
        return out;
    }
}
