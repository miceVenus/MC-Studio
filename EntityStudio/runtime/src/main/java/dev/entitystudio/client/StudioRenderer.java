package dev.entitystudio.client;

import com.mojang.blaze3d.vertex.*;
import dev.entitystudio.*;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.entity.*;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.util.Mth;
import net.minecraft.world.phys.Vec3;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.SubscribeEvent;
import net.neoforged.fml.common.EventBusSubscriber;
import net.neoforged.neoforge.client.event.EntityRenderersEvent;

@EventBusSubscriber(modid=EntityStudio.ID,value=Dist.CLIENT)
public final class StudioRenderer extends MobRenderer<StudioMob,StudioModel<StudioMob>> {
    private final ResourceLocation skin;

    @SubscribeEvent
    public static void register(EntityRenderersEvent.RegisterRenderers event) {
        for (var entry:EntityStudio.SPECIES.values()) {
            event.registerEntityRenderer(entry.type().get(),ctx->new StudioRenderer(ctx,entry.def()));
        }
    }
    private StudioRenderer(EntityRendererProvider.Context ctx,Definition def) {
        super(ctx,new StudioModel<StudioMob>(def){
            @Override protected boolean striking(StudioMob e){return e.frame()>=0;}
            @Override protected void attack(StudioMob e,float partial){sample(e.animationClip(),e.animationTime(partial),1);}
        },def.body().width()*.56f);
        String base="textures/entity/"+def.key();
        skin=ResourceLocation.fromNamespaceAndPath(EntityStudio.ID,base+".png");
        addLayer(new GlowLayer<>(this,ResourceLocation.fromNamespaceAndPath(EntityStudio.ID,base+"_glow.png")));
    }
    @Override public ResourceLocation getTextureLocation(StudioMob e) {return skin;}
    @Override protected void setupRotations(StudioMob e,PoseStack ps,float age,float yaw,float partial,float scale) {
        super.setupRotations(e,ps,age,e.frame()>=0?e.heading():yaw,partial,scale);
    }
    @Override public void render(StudioMob e,float yaw,float partial,PoseStack ps,MultiBufferSource source,int light) {
        super.render(e,yaw,partial,ps,source,light);
        int tick=e.frame();
        boolean visible=tick>=0 && e.hit()>0 && tick>=e.warningFrom() && tick<=e.hit()+6 && !e.isInvisible();
        e.noteDraw(tick>=0?e.animationTime(e.level().tickRateManager().isFrozen()?0:partial):-1,visible);
        if (!visible) return;
        float t=tick+(e.level().tickRateManager().isFrozen()?0:partial);
        var offset=e.decalOffset();
        var region=e.impactRegion();
        var v=source.getBuffer(RenderType.debugQuads());
        if (region.isPresent() && region.get().spec().kind().equals("sweep")) {
            var sweep=region.get();
            float rad=sweep.spec().radius()/16;
            int color=tick<e.hit()?0xfffeb33a:0xff62ffe2;
            // Project the sweep at contact onto the floor. Rings show its successive footprints.
            int last=sweep.path().size()-1;
            for (int i=0;i<=last;i++) {
                if(i%Math.max(1,(last+5)/6)!=0 && i!=last) continue;
                var pivot=sweep.path().get(i).subtract(e.position());
                ps.pushPose();
                ps.translate(pivot.x,offset.y+.032+i*.004/Math.max(1,last),pivot.z);
                ring(ps,v,0,rad,0,(0xffffff&color)|0x1a000000,0);
                ring(ps,v,Math.max(0,rad-.048f),rad,.004f,color,i==last?0:2);
                if(i==last) spikes(ps,v,rad,tick<e.hit()?.18f:.56f,color);
                ps.popPose();
            }
            return;
        }
        if(region.isPresent()) {
            ps.pushPose();
            ps.translate(0,offset.y+.036,0);
            footprint(e,region.get(),ps,v,tick<e.hit()?0xfffeb33a:0xff62ffe2);
            ps.popPose();
            return;
        }
        ps.pushPose();
        ps.translate(offset.x,offset.y+.036,offset.z);
        float r=e.radius();
        if (tick<e.hit()) {
            float progress=(t-e.warningFrom())/Math.max(1,e.hit()-e.warningFrom());
            ring(ps,v,0,r,0,0x3bff8129,0);
            ring(ps,v,r-.066f,r,.007f,0xffffb035,0);
            ring(ps,v,r-.15f,r-.10f,.011f,0xffffe19a,3);
            float ripple=progress*(r-.18f);
            ring(ps,v,Math.max(0,ripple-.075f),ripple,.014f,0xeeffcc65,0);
            spikes(ps,v,r,.18f+.1f*progress,0xffffd25c);
        } else {
            float q=Mth.clamp((t-e.hit())/7,0,1);
            int alpha=Math.round((1-q)*255)<<24;
            ring(ps,v,r-.13f,r,.010f,alpha|0xff4122,0);
            ring(ps,v,0,r,.004f,(Math.round((1-q)*88)<<24)|0xff4e20,0);
            ring(ps,v,r-.04f,r,.025f,alpha|0xffefbc,4);
            spikes(ps,v,r,.92f*(1-q),alpha|0x67fff2);
        }
        ps.popPose();
    }
    /** Top-down projection of a custom authored region, including tilted boxes and sectors. */
    private static void footprint(StudioMob e,RigPose.Region region,PoseStack p,VertexConsumer v,int color) {
        var a=region.anchor();
        var s=region.spec();
        var feet=e.position();
        var origin=a.position().subtract(feet);
        float r=s.radius()/16;
        int fill=(color&0xffffff)|0x30000000;
        switch(s.kind()) {
            case "box" -> {
                var corners=new Vec3[8];
                for(int i=0;i<8;i++) corners[i]=a.offsetPixels(
                        s.size()[0]*((i&1)-.5),s.size()[1]*(((i>>1)&1)-.5),s.size()[2]*(((i>>2)&1)-.5)).subtract(feet);
                for(int i=0;i<8;i++) for(int j=1;j<=4;j*=2)
                    if((i&j)==0) line(p,v,corners[i],corners[i+j],.025,color);
            }
            case "sphere","capsule","ray" -> {
                var tip=a.offsetPixels(0,0,s.length()).subtract(feet);
                if(s.length()>0) {
                    line(p,v,origin,tip,r,fill);
                    line(p,v,origin,tip,.027,color);
                }
                if(r>0) for(var pt:s.length()>0?new Vec3[]{origin,tip}:new Vec3[]{origin}) {
                    p.pushPose();p.translate(pt.x,0,pt.z);
                    ring(p,v,0,r,0,fill,0);
                    ring(p,v,Math.max(0,r-.05f),r,.005f,color,0);
                    p.popPose();
                }
            }
            case "sector","cylinder" -> {
                boolean wedge=s.kind().equals("sector");
                double angle=Math.toRadians(wedge?s.angle():360);
                Vec3 prevTop=null,prevBase=null;
                for(int i=0;i<=48;i++) {
                    double rad=angle*(i/48.0-.5),x=Math.sin(rad)*s.radius(),z=Math.cos(rad)*s.radius();
                    var top=a.offsetPixels(x,s.height()*.5,z).subtract(feet);
                    var base=a.offsetPixels(x,-s.height()*.5,z).subtract(feet);
                    if(i>0) {line(p,v,prevTop,top,.02,color);line(p,v,prevBase,base,.02,color);}
                    if(i%8==0)line(p,v,top,base,.018,color);
                    if(wedge && (i==0 || i==48)) {
                        line(p,v,top,a.offsetPixels(0,s.height()*.5,0).subtract(feet),.02,color);
                        line(p,v,base,a.offsetPixels(0,-s.height()*.5,0).subtract(feet),.02,color);
                    }
                    prevTop=top;prevBase=base;
                }
            }
        }
    }
    private static void line(PoseStack p,VertexConsumer v,Vec3 a,Vec3 b,double half,int c) {
        var u=b.subtract(a);
        double mag=u.horizontalDistance();
        if(mag<.00001 || half<=0)return;
        float dx=(float)(-u.z*half/mag),dz=(float)(u.x*half/mag);
        v.addVertex(p.last(),(float)a.x+dx,0,(float)a.z+dz).setColor(c);
        v.addVertex(p.last(),(float)b.x+dx,0,(float)b.z+dz).setColor(c);
        v.addVertex(p.last(),(float)b.x-dx,0,(float)b.z-dz).setColor(c);
        v.addVertex(p.last(),(float)a.x-dx,0,(float)a.z-dz).setColor(c);
    }
    private static void ring(PoseStack p,VertexConsumer v,float inner,float outer,float h,int tint,int dash) {
        int sides=64;
        for (int i=0;i<sides;i++) {
            if (dash>0 && i%dash==0) continue;
            float a=i*Mth.TWO_PI/sides,b=(i+1)*Mth.TWO_PI/sides;
            point(p,v,inner,a,h,tint);point(p,v,outer,a,h,tint);
            point(p,v,outer,b,h,tint);point(p,v,inner,b,h,tint);
        }
    }
    private static void spikes(PoseStack p,VertexConsumer v,float r,float height,int c) {
        for (int i=0;i<16;i++) {
            float a=i*Mth.TWO_PI/16;
            point(p,v,r-.12f,a,.02f,c);point(p,v,r-.05f,a-.044f,.048f,c);
            point(p,v,r,a,height*(i%2==0?1:.57f),c);point(p,v,r-.05f,a+.044f,.048f,c);
        }
    }
    private static void point(PoseStack p,VertexConsumer v,float r,float a,float y,int c) {
        v.addVertex(p.last(),Mth.cos(a)*r,y,Mth.sin(a)*r).setColor(c);
    }
}
