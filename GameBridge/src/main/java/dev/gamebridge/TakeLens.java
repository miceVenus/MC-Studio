package dev.gamebridge;

import com.google.gson.*;
import com.mojang.blaze3d.vertex.PoseStack;
import java.util.*;
import net.minecraft.client.*;
import net.minecraft.client.renderer.*;
import net.minecraft.world.entity.animal.Sheep;
import net.minecraft.world.phys.*;
import net.neoforged.neoforge.client.event.*;
import net.neoforged.neoforge.common.NeoForge;
import static dev.gamebridge.Jsons.*;

/** Render-thread measurements. Coordinates are camera-relative, matrices are column-major. */
final class TakeLens {
    record Beam(String cast,String scope,int subject,int tick,Vec3 from,Vec3 end,String phase,boolean performance) {}
    private final ClientView view;
    private final GameBridge bridge;
    private final Map<Integer,JsonObject> drawsThisFrame=new HashMap<>();
    private long matrixFrame;
    private float[] modelView,projection;
    private Beam current,measured;
    private CloudStatus previousClouds;
    volatile long draws;
    TakeLens(GameBridge bridge,ClientView view){
        this.bridge=bridge;
        this.view=view;
        NeoForge.EVENT_BUS.addListener(this::stage);
        NeoForge.EVENT_BUS.addListener(this::living);
    }
    void begin(){drawsThisFrame.clear();}
    void fixedSky(boolean active){
        var mc=Minecraft.getInstance();
        mc.execute(()->{
            var clouds=mc.options.cloudStatus();
            if(active && previousClouds==null){
                previousClouds=clouds.get();
                clouds.set(CloudStatus.OFF);
            }else if(!active && previousClouds!=null){
                clouds.set(previousClouds);
                previousClouds=null;
            }
        });
    }
    private void living(RenderLivingEvent.Post<?,?> e){
        if(!view.recordingFrame())return;
        var actor=e.getEntity();
        var f=e.getPartialTick();
        var box=actor.getBoundingBox().move(actor.getPosition(f).subtract(actor.position()));
        var sample=obj("frame",view.frameNumber()+1,"uuid",actor.getStringUUID(),"feet",vec(actor.getPosition(f)),
                "box",new double[]{box.minX,box.minY,box.minZ,box.maxX,box.maxY,box.maxZ},
                "partialTick",f,"age",actor.tickCount,"bodyYaw",actor.yBodyRot,"headYaw",actor.yHeadRot,
                "packedLight",e.getPackedLight(),"invisible",actor.isInvisible(),
                "renderer",e.getRenderer().getClass().getName(),"model",e.getRenderer().getModel().getClass().getName());
        if(actor instanceof Sheep s)sample.addProperty("wool",lower(s.getColor()));
        drawsThisFrame.put(actor.getId(),sample);
    }
    JsonObject drawn(int id){return drawsThisFrame.get(id);}
    void attach(JsonObject out,long frame){
        var mc=Minecraft.getInstance();
        var opt=mc.options;
        if(matrixFrame==frame && projection!=null){
            out.add("matrices",obj("modelView",modelView,"projection",projection,"space","camera_relative","order","column_major"));
        }
        out.add("renderSettings",obj("graphics",lower(opt.graphicsMode().get()),"gamma",opt.gamma().get(),
            "ambientOcclusion",opt.ambientOcclusion().get(),"mipmap",opt.mipmapLevels().get(),
            "entityDistance",opt.entityDistanceScaling().get(),"renderDistance",opt.renderDistance().get(),
            "packs",mc.getResourcePackRepository().getSelectedIds(),"bobView",opt.bobView().get(),
            "clouds",lower(opt.getCloudsType()),"shader",mc.gameRenderer.currentEffect()==null?"none":mc.gameRenderer.currentEffect().getName(),
            "gpu",org.lwjgl.opengl.GL11.glGetString(org.lwjgl.opengl.GL11.GL_RENDERER),"java",System.getProperty("java.version")));
    }
    void receive(Beam beam){
        Minecraft.getInstance().execute(()->{
            current=beam;
            if(beam==null || beam.performance)return;
            var mc=Minecraft.getInstance();
            if(mc.level!=null && valid(beam))view.observe("gamebridge",mc.level.getEntity(beam.subject),
                    obj("event","vfx.received","cast",beam.cast,"skillTick",beam.tick,"phase",beam.phase));
        });
    }
    private boolean valid(Beam beam){
        return bridge.lab!=null && beam.scope.equals(bridge.lab.trace.scope);
    }
    private static int[] pixels(Minecraft mc){
        try(var image=Screenshot.takeScreenshot(mc.getMainRenderTarget())){return image.getPixelsRGBA();}
    }
    private void stage(RenderLevelStageEvent e){
        if(e.getStage()!=RenderLevelStageEvent.Stage.AFTER_LEVEL)return;
        if(view.recordingFrame()){
            modelView=e.getModelViewMatrix().get(new float[16]);
            projection=e.getProjectionMatrix().get(new float[16]);
            matrixFrame=view.frameNumber()+1;
        }
        // Host VFX are never replaced. This diagnostic line is only sent by the vanilla fixture.
        var beam=current;
        if(beam==null || !valid(beam))return;
        var mc=Minecraft.getInstance();
        boolean first=measured!=beam && !beam.performance;
        long start=System.nanoTime();
        int[] before=first?pixels(mc):null;
        var stack=new PoseStack();
        stack.mulPose(e.getModelViewMatrix());
        var buffers=mc.renderBuffers().bufferSource();
        var type=RenderType.lines();
        double width=beam.phase.equals("active")?.15:.045;
        // The fixed range aims down at the player. Rotate the narrow guide onto the
        // measured segment instead of drawing the entire axis-aligned bounding box.
        var delta=beam.end.subtract(beam.from);
        var relative=beam.from.subtract(e.getCamera().getPosition());
        stack.translate(relative.x,relative.y,relative.z);
        if(delta.lengthSqr()>1e-12){
            var unit=delta.normalize();
            stack.mulPose(new org.joml.Quaternionf().rotationTo(0,0,1,(float)unit.x,(float)unit.y,(float)unit.z));
        }
        var box=new AABB(-width,-width,0,width,width,delta.length());
        LevelRenderer.renderLineBox(stack,buffers.getBuffer(type),box,1f,beam.phase.equals("warning")?.9f:.22f,.19f,
                beam.phase.equals("fade")?.4f:1f);
        buffers.endBatch(type);
        draws++;
        if(first){
            measured=beam;
            int[] after=pixels(mc);
            int changed=0;
            for(int i=0;i<Math.min(before.length,after.length);i++)if(((before[i]^after[i])&0xffffff)!=0)changed++;
            view.observe("gamebridge",mc.level.getEntity(beam.subject),
                    obj("event","vfx.rendered","cast",beam.cast,"skillTick",beam.tick,"phase",beam.phase,
                            "from",vec(beam.from),"endpoint",vec(beam.end),
                            "proof","rgb_delta","changedPixels",changed,"probeMs",(System.nanoTime()-start)/1e6));
        }
    }
}
