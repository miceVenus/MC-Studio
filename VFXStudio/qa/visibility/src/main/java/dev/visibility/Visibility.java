package dev.visibility;

import com.google.gson.*;
import dev.entitystudio.StudioMob;
import java.nio.file.*;
import java.util.function.*;
import net.minecraft.client.*;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.level.block.Blocks;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.InterModComms;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.client.event.ViewportEvent;

@Mod("visibility")
public final class Visibility {
    public static int hidden=-1,skipped=0;
    private static String scene="";
    private static float roll,far;
    public Visibility(IEventBus bus){
        String token=System.getProperty("gamebridge.session","");
        if(!token.matches("[a-f0-9]{32}")||!Files.isDirectory(Path.of(".bridge",token)))return;
        bus.addListener((InterModEnqueueEvent e)->{
            Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>> client=callback->Visibility::view;
            Function<BiConsumer<Entity,JsonObject>,BiFunction<Entity,JsonObject,JsonObject>> local=callback->Visibility::lab;
            InterModComms.sendTo("gamebridge","lab.client.v1",()->client);
            InterModComms.sendTo("gamebridge","lab.v1",()->local);
        });
        NeoForge.EVENT_BUS.addListener((ViewportEvent.ComputeCameraAngles e)->{
            if(scene.equals("reverse"))e.setRoll(180);
            roll=e.getRoll();
        });
        NeoForge.EVENT_BUS.addListener((ViewportEvent.RenderFog e)->{
            if(scene.equals("fog")){e.setNearPlaneDistance(0);e.setFarPlaneDistance(5);e.setCanceled(true);}
            far=e.getFarPlaneDistance();
        });
    }
    private static JsonObject lab(Entity target,JsonObject args){
        var p=(ServerPlayer)target;
        var w=p.serverLevel();
        if(!w.getServer().isSingleplayer()||!w.dimension().equals(net.minecraft.world.level.Level.OVERWORLD)||
                !args.get("action").getAsString().equals("prepare"))throw new IllegalStateException("Test arena only");
        String env=args.get("env").getAsString();
        // Only the standard disposable lab arena. Reset by GameBridge after each trial.
        p.setHealth(p.getMaxHealth());p.setAirSupply(300);p.getFoodData().setFoodLevel(20);
        if(env.equals("water")||env.equals("bright")){
            for(int x=-6;x<=6;x++)for(int z=-5;z<=8;z++)
                for(int y=env.equals("water")?208:207;y<=(env.equals("water")?211:207);y++)
                    w.setBlock(new BlockPos(x,y,z),(y==207?Blocks.SEA_LANTERN:Blocks.WATER).defaultBlockState(),2);
        }
        return new JsonObject();
    }
    private static JsonObject view(Entity target,JsonObject a){
        var mc=Minecraft.getInstance();
        switch(a.get("action").getAsString()){
            case "scene" -> {
                scene=a.get("env").getAsString();hidden=-1;skipped=0;
                mc.options.particles().set(ParticleStatus.valueOf(a.get("particles").getAsString()));
            }
            case "mute" -> hidden=a.get("off").getAsBoolean()?target.getId():-1;
            case "status" -> {}
            default -> throw new IllegalArgumentException();
        }
        var result=new JsonObject();
        var cam=mc.gameRenderer.getMainCamera();
        result.addProperty("first",cam.getEntity()==mc.player&&mc.options.getCameraType()==CameraType.FIRST_PERSON);
        result.addProperty("hud",!mc.options.hideGui);
        result.addProperty("particles",mc.options.particles().get().name());
        result.addProperty("liquid",cam.getFluidInCamera().name());
        result.addProperty("pitch",cam.getXRot());result.addProperty("yaw",cam.getYRot());
        result.addProperty("roll",roll);result.addProperty("fog",far);
        result.addProperty("skipped",skipped);result.addProperty("muted",hidden>=0);
        result.addProperty("dayTime",mc.level.getDayTime()%24000);
        var pos=cam.getPosition();
        result.add("eye",new Gson().toJsonTree(new double[]{pos.x,pos.y,pos.z}));
        if(target instanceof StudioMob m){
            result.addProperty("warning",m.warningFrom());result.addProperty("hit",m.hit());
            result.addProperty("clip",m.animationClip());result.addProperty("pose",m.frame());
        }
        return result;
    }
}
