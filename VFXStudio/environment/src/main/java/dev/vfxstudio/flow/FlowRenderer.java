package dev.vfxstudio.flow;

import com.mojang.blaze3d.vertex.PoseStack;
import com.mojang.blaze3d.vertex.VertexConsumer;
import java.util.List;
import net.minecraft.client.Camera;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.renderer.RenderType;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.phys.Vec3;
import net.neoforged.neoforge.client.event.RenderLevelStageEvent;
import net.neoforged.neoforge.common.NeoForge;
import org.joml.Vector3f;

/** Render directly from the current world. No entity, level or particle survives a frame. */
final class FlowRenderer {
    private static final int MAX_VERTICES=60000;
    private final List<Catalog.Stream> streams;
    private FlowRenderer(List<Catalog.Stream> data){streams=data;}
    static void install(List<Catalog.Stream> data){
        var renderer=new FlowRenderer(data);
        NeoForge.EVENT_BUS.addListener(renderer::render);
    }
    private static boolean visible(Catalog.Stream stream,ClientLevel level,Vec3 eye,String dimension){
        if(!stream.data.dimension().equals(dimension))return false;
        boolean near=false;
        for(int i=0;i<stream.gates.length;i++){
            var pos=stream.gates[i];
            if(!level.hasChunkAt(pos))return false;
            var id=BuiltInRegistries.BLOCK.getKey(level.getBlockState(pos).getBlock()).toString();
            if(!stream.data.activation().get(i).block().equals(id))return false;
            if(pos.distToCenterSqr(eye)<112*112)near=true;
        }
        return near;
    }
    private void render(RenderLevelStageEvent event){
        if(event.getStage()!=RenderLevelStageEvent.Stage.AFTER_PARTICLES)return;
        var mc=Minecraft.getInstance();
        ClientLevel level=mc.level;
        if(level==null||mc.player==null)return;
        Camera camera=event.getCamera();
        String dimension=level.dimension().location().toString();
        var buffers=mc.renderBuffers().bufferSource();
        var type=RenderType.debugQuads();
        Stroke stroke=null;
        double time=level.getGameTime()+(level.tickRateManager().isFrozen()?0.0:event.getPartialTick().getGameTimeDeltaPartialTick(false));
        for(var stream:streams){
            if(!visible(stream,level,camera.getPosition(),dimension))continue;
            if(stroke==null)stroke=new Stroke(buffers.getBuffer(type),event.getPoseStack().last(),camera);
            stroke.path(level,stream,time);
            if(stroke.vertices>=MAX_VERTICES)break;
        }
        if(stroke!=null)buffers.endBatch(type);
    }
    private static final class Stroke {
        private final VertexConsumer target;
        private final PoseStack.Pose pose;
        private final Vec3 eye,right,up,look;
        private int vertices=0;
        private static Vec3 vec(Vector3f v){return new Vec3(v.x,v.y,v.z);}
        Stroke(VertexConsumer target,PoseStack.Pose pose,Camera camera){
            this.target=target;this.pose=pose;this.eye=camera.getPosition();
            this.right=vec(camera.getLeftVector()).scale(-1);this.up=vec(camera.getUpVector());
            this.look=vec(camera.getLookVector());
        }
        private void vertex(Vec3 p,int color){
            target.addVertex(pose,(float)(p.x-eye.x),(float)(p.y-eye.y),(float)(p.z-eye.z)).setColor(color);
        }
        private void quad(Vec3 a,Vec3 b,Vec3 c,Vec3 d,int color,double alpha){
            if(vertices+4>MAX_VERTICES||alpha<.004)return;
            int tint=color|(Math.clamp(Math.round(alpha*255),0,255)<<24);
            vertex(a,tint);vertex(b,tint);vertex(c,tint);vertex(d,tint);
            vertices+=4;
        }
        private void jewel(Vec3 p,double width,double height,int color,double a){
            var x=right.scale(width);var y=up.scale(height);
            quad(p.subtract(x),p.subtract(y),p.add(x),p.add(y),color,a);
        }
        private void streak(Vec3 p,Vec3 q,double w,int color,double a){
            var delta=q.subtract(p).cross(look).normalize().scale(w);
            quad(p.subtract(delta),p.add(delta),q.add(delta),q.subtract(delta),color,a);
        }
        private void spark(Vec3 p,double r,int color,double a){
            jewel(p,r*3.8,r*3.8,color,.06*a);
            jewel(p,r*2.2,r*2.2,color,.22*a);
            jewel(p,r*2.65,r*.29,color,.85*a);
            jewel(p,r*.32,r*2.65,color,.85*a);
            jewel(p,r,r,color,.98*a);
            jewel(p,r*.55,r*.55,0xffffff,a);
        }
        private void path(ClientLevel level,Catalog.Stream line,double t){
            var style=line.data.style();
            boolean closed=line.data.path().closed();
            double length=line.length,span=closed?length:length+style.trail();
            int segments=Math.clamp((long)Math.ceil(style.trail()*15),5,48);
            double glow=style.glow();
            for(int j=0;j<style.count();j++){
                double head=Catalog.Stream.wrap(t*style.speed()+span*j/style.count(),span);
                Vec3 last=null;
                for(int k=0;k<=segments;k++){
                    if(vertices>=MAX_VERTICES)return;
                    double u=k/(double)segments;
                    double d=head-u*style.trail();
                    if(!closed&&(d<0||d>length))continue;
                    var p=line.at(d);
                    if(!level.hasChunkAt(BlockPos.containing(p))){last=null;continue;}
                    double fade=glow*Math.pow(1-u,1.2)*(closed?1:Math.clamp(Math.min(d,length-d)/.14,.12,1));
                    if(last!=null){
                        streak(p,last,.112*(1-u)+.019,line.base,.13*fade);
                        streak(p,last,.044*(1-u)+.007,line.base,.89*fade);
                        streak(p,last,.014*(1-u)+.003,k<3?line.tip:0xe0fff4,fade);
                    }
                    if(k==0)spark(p,.102,line.tip,fade);
                    if(k%3==2){
                        double h=k*1.84+j*3.12;
                        jewel(p.add(.12*Math.cos(h),.25*Math.sin(h)+.052,.23*Math.cos(h)),.028,.046,line.base,fade);
                    }
                    last=p;
                }
            }
            for(int i=0;i<60&&vertices<MAX_VERTICES;i++){
                var p=line.at(length*i/60);
                if(!level.hasChunkAt(BlockPos.containing(p)))continue;
                double a=t*.022+i*7.12;
                Vec3 q=p.add(.45*Math.sin(a),.42*Math.sin(a*.7+3),.56*Math.cos(a*1.5));
                int rgb=i%3==0?line.tip:line.base;
                double alpha=glow*(.58+.36*Math.cos(a*.6));
                if(i%6==0)spark(q,.035,rgb,alpha);else jewel(q,.019,.03,rgb,alpha);
            }
        }
    }
}
