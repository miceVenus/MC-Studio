package dev.entitystudio.client;

import com.mojang.blaze3d.vertex.*;
import dev.entitystudio.*;
import java.util.*;
import net.minecraft.client.Minecraft;
import net.minecraft.client.model.EntityModel;
import net.minecraft.client.model.geom.*;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.LivingEntity;

/** Logical pose stays independent of the selected render mesh. */
public class StudioModel<T extends LivingEntity> extends EntityModel<T> {
    public static final int BENCHMARK_API=1;
    // Optional read-only counters consumed immediately by the lab in RenderLivingEvent.Post.
    // Pose CPU time, mesh submission time, selected tier, tier count, solved (vs reused), submissions.
    public final long[] benchmarkTimes=new long[6];
    private boolean measuring;
    private static final float DEG=(float)Math.PI/180f;
    private final Map<String,ModelPart> rig=new LinkedHashMap<>();
    private final Map<T,Cached> snapshots=new WeakHashMap<>();
    private final Map<Integer,RenderMesh> meshes=new HashMap<>();
    private final Set<String> merged=new HashSet<>();
    private final Definition definition;
    private final Motion.Graph graph;
    private int meshKey;
    private float partial;
    private Motion controller;
    Frame frame;
    private static final class Cached {
        int bucket,tier;
        String clip;
        double exactTime;
        long version;
        boolean strike,hurt,moving;
        final List<ModelPart> parts=new ArrayList<>();
    }

    static Motion.Graph graph(Definition def) {
        return StudioModel.class.getResource("/entitystudio/motion/"+def.key()+".json")==null?null:
                Definition.resource("motion/"+def.key(),Motion.Graph.class);
    }
    StudioModel(Definition def){this(def,graph(def));}
    StudioModel(Definition def,Motion.Graph graph) {
        definition=def;this.graph=graph;
        for(var bone:def.bones()) {
            var p=bone.pivot();var a=bone.rotate();
            var part=empty();
            part.setInitialPose(PartPose.offsetAndRotation(p[0],(bone.parent()==null?24:0)-p[1],-p[2],
                    a[0]*DEG,-a[1]*DEG,-a[2]*DEG));
            rig.put(bone.name(),part);
        }
        if(def.visual()!=null)for(var p:def.visual().pieces())if(!p.bone().equals(p.source()))merged.add(p.source());
    }
    private static ModelPart empty(){return new ModelPart(List.of(),Map.of());}
    Frame request(){
        return new Frame(rig.keySet(),definition.clips().keySet(),definition.visual()==null?Map.of():definition.visual().groups());
    }
    private RenderMesh mesh(boolean glow) {
        int key=meshKey+(glow?1:0);
        return meshes.computeIfAbsent(key,k->new RenderMesh(definition,k/4,glow,(k&2)!=0));
    }
    protected void sample(String name,double time,float weight) {
        if(weight<=0)return;
        var clip=definition.clips().get(name);
        for(String key:clip.tracks().keySet()) {
            var bone=rig.get(key);
            var v=RigPose.sample(clip,key,time,controller.queries);
            bone.x+=weight*v[0];bone.y-=weight*v[1];bone.z-=weight*v[2];
            bone.xRot+=weight*DEG*v[3];bone.yRot-=weight*DEG*v[4];bone.zRot-=weight*DEG*v[5];
            bone.xScale+=weight*(v[6]-1);bone.yScale+=weight*(v[7]-1);bone.zScale+=weight*(v[8]-1);
        }
    }
    @Override public void prepareMobModel(T e,float walk,float pace,float fraction) {
        partial=e.level().tickRateManager().isFrozen()?0:fraction;
    }
    protected boolean striking(T e){return e.swinging;}
    protected void attack(T e,float partial){sample(definition.attack().clip(),e.getAttackAnim(partial)*definition.duration(),1);}

    private int tier(T e) {
        if(definition.visual()==null || (frame!=null && frame.full))return 0;
        var tiers=definition.visual().tiers();
        if(measuring){
            int requested=Integer.getInteger("entitystudio.benchmark.tier",-1);
            if(requested>=0 && requested<tiers.length)return requested;
        }
        if(tiers.length==1)return 0;
        double distance=Minecraft.getInstance().gameRenderer.getMainCamera().getPosition().distanceToSqr(e.position());
        int i=0;
        while(i+1<tiers.length && distance>=Math.pow(tiers[i+1].distance(),2))i++;
        return i;
    }
    @Override public void setupAnim(T e,float walk,float pace,float age,float yaw,float pitch) {
        measuring=Boolean.getBoolean("entitystudio.benchmark.measure");
        if(!measuring){pose(e,walk,pace,age,yaw,pitch);return;}
        Arrays.fill(benchmarkTimes,0);
        long start=System.nanoTime();
        try {pose(e,walk,pace,age,yaw,pitch);}
        finally {benchmarkTimes[0]=System.nanoTime()-start;}
    }
    private void pose(T e,float walk,float pace,float age,float yaw,float pitch) {
        int tier=tier(e);
        if(measuring){
            benchmarkTimes[2]=tier;
            benchmarkTimes[3]=definition.visual()==null?1:definition.visual().tiers().length;
        }
        meshKey=tier*4+(frame!=null&&!Collections.disjoint(merged,frame.hidden)?2:0);
        for(var entry:rig.entrySet()){
            var p=entry.getValue();
            p.resetPose();
            p.visible=frame==null||!frame.hidden.contains(entry.getKey());
        }
        if(Boolean.getBoolean("entitystudio.benchmark.animationOff"))return;
        controller=Motion.of(e,definition,graph);
        float time=e.tickCount+partial;
        boolean strike=striking(e);
        String clip=frame==null?null:frame.clip;
        int hz=definition.visual()==null?0:definition.visual().tiers()[tier].hz();
        if(clip!=null&&!frame.throttle)hz=0;
        Cached snapshot=null;
        if(hz>0){
            int bucket=Math.floorDiv(e.tickCount,20/hz);
            snapshot=snapshots.computeIfAbsent(e,k->new Cached());
            if(!snapshot.parts.isEmpty() && snapshot.bucket==bucket && snapshot.tier==tier &&
               Objects.equals(clip,snapshot.clip) && (clip==null || frame.tick>=snapshot.exactTime) &&
               snapshot.version==controller.version() && snapshot.strike==strike && snapshot.hurt==(e.hurtTime>0)
               && snapshot.moving==(pace>.025f)) {
                int i=0;
                for(var p:rig.values())p.copyFrom(snapshot.parts.get(i++));
                if(frame!=null)frame.reusePose(snapshot.exactTime);
                return;
            }
            snapshot.bucket=bucket;snapshot.tier=tier;snapshot.strike=strike;
            snapshot.clip=clip;snapshot.exactTime=clip==null?0:frame.tick;
            snapshot.hurt=e.hurtTime>0;snapshot.moving=pace>.025f;
        }else if(!snapshots.isEmpty())snapshots.remove(e);
        if(measuring)benchmarkTimes[4]=1;
        if(clip!=null){
            controller.observe(e,time,walk,pace,yaw,pitch,strike);
            sample(clip,frame.tick,1);
        }else if(!controller.apply(e,rig,time,walk,pace,yaw,pitch,strike)){
            if(strike)attack(e,partial);
            else{
                float stride=Mth.clamp(pace*2.5f,0,1);
                sample("idle",time,1-stride);
                sample("walk",walk*2.2f,stride);
            }
        }
        if(snapshot!=null){
            snapshot.version=controller.version();
            int i=0;
            for(var p:rig.values()){
                if(snapshot.parts.size()==i)snapshot.parts.add(empty());
                snapshot.parts.get(i++).copyFrom(p);
            }
        }
    }
    @Override public void renderToBuffer(PoseStack ps,VertexConsumer v,int light,int overlay,int color) {
        submit(false,ps,v,light,overlay,color);
        if(frame!=null)frame.submitted(meshKey/4,light);
    }
    private void submit(boolean glow,PoseStack ps,VertexConsumer v,int light,int overlay,int color){
        if(!measuring){mesh(glow).render(rig,ps,v,light,overlay,color);return;}
        long start=System.nanoTime();
        mesh(glow).render(rig,ps,v,light,overlay,color);
        benchmarkTimes[1]+=System.nanoTime()-start;
        benchmarkTimes[5]++;
    }
    boolean hasGlow(){return (frame==null||frame.glow)&&!Boolean.getBoolean("entitystudio.benchmark.glowOff")&&!mesh(true).empty();}
    void glow(PoseStack ps,VertexConsumer v,int light,int overlay){submit(true,ps,v,light,overlay,-1);}
}
