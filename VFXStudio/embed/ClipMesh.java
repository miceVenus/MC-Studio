package studio.embed;

import com.mojang.blaze3d.vertex.*;
import net.minecraft.client.Camera;
import net.minecraft.world.phys.Vec3;
import org.joml.Vector3f;

/** Batches the sampled geometry into the world's depth-tested translucent pass.
 * Camera-facing quads are oriented here, after transforming the socket into world coordinates. */
final class ClipMesh implements VfxClip.Sink {
    private final VertexConsumer out;
    private final PoseStack.Pose pose;
    private final Vec3 eye,right,up,look;
    private VfxPlayer.Pose anchor;
    private Vec3 origin;
    private int color,vertices;
    private int limit;
    ClipMesh(VertexConsumer out, PoseStack pose, Camera camera) {
        this.out=out;this.pose=pose.last();eye=camera.getPosition();
        right=vec(camera.getLeftVector()).scale(-1);up=vec(camera.getUpVector());look=vec(camera.getLookVector());
    }
    private static Vec3 vec(Vector3f p){return new Vec3(p.x,p.y,p.z);}
    int count(){return vertices;}
    void bind(VfxPlayer.Pose a,int maxVertices){
        anchor=a;origin=a.position().subtract(eye);limit=vertices+maxVertices;
    }
    private Vec3 pos(float[] v,int at){return point(v[at],v[at+1],v[at+2]);}
    private Vec3 point(double x,double y,double z){
        return origin.add(anchor.right().scale(x)).add(anchor.up().scale(y)).add(anchor.forward().scale(z));
    }
    private static int channel(double v){return Math.clamp(Math.round(v*255),0,255);}
    private static int tint(float[] a,double opacity){
        return channel(a[3]*opacity)<<24|channel(a[0])<<16|channel(a[1])<<8|channel(a[2]);
    }
    private void vertex(Vec3 p){
        out.addVertex(pose,(float)p.x,(float)p.y,(float)p.z).setColor(color);
    }
    private void quad(Vec3 a,Vec3 b,Vec3 c,Vec3 d){
        if(vertices+4>limit||(color>>>24)==0)return;
        vertex(a);vertex(b);vertex(c);vertex(d);vertices+=4;
    }
    private void plane(Vec3 p,Vec3 r,Vec3 u){
        quad(p.subtract(r).subtract(u),p.add(r).subtract(u),p.add(r).add(u),p.subtract(r).add(u));
    }
    private void strip(Vec3 p,Vec3 q,double width){
        var v=q.subtract(p).cross(look).normalize().scale(width);
        quad(p.subtract(v),p.add(v),q.add(v),q.subtract(v));
    }
    private void tube(Vec3 p,Vec3 q,double radius,int sides,double taper){
        var axis=q.subtract(p).normalize();
        if(axis.lengthSqr()<.5||radius<.0001)return;
        var x=axis.cross(Math.abs(axis.y)<.94?new Vec3(0,1,0):new Vec3(1,0,0)).normalize().scale(radius);
        var y=axis.cross(x);
        Vec3 u=p.add(x),v=q.add(x.scale(taper));
        for(int j=1;j<=sides;j++){
            double angle=j*Math.PI*2/sides;
            var delta=x.scale(Math.cos(angle)).add(y.scale(Math.sin(angle)));
            var a=p.add(delta);var b=q.add(delta.scale(taper));
            quad(u,a,b,v);u=a;v=b;
        }
    }
    private void box(float[] v){
        double x=v[4],y=v[5],z=v[6],a=x+v[7],b=y+v[8],c=z+v[9];
        Vec3 p=point(x,y,z),q=point(a,y,z),r=point(a,b,z),s=point(x,b,z);
        Vec3 d=point(x,y,c),e=point(a,y,c),f=point(a,b,c),g=point(x,b,c);
        quad(p,q,r,s);quad(d,g,f,e);quad(p,s,g,d);quad(q,e,f,r);quad(p,d,e,q);quad(s,r,f,g);
    }
    private void billboard(float[] v){
        var p=pos(v,4).add(right.scale(v[10])).add(up.scale(v[11])).add(look.scale(v[12]));
        int kind=(int)v[8];double angle=v[9]+(kind==4?Math.PI*.25:0);
        double c=Math.cos(angle)*v[7],s=Math.sin(angle)*v[7];
        var r=right.scale(c).add(up.scale(s));var u=up.scale(c).subtract(right.scale(s));
        switch(kind){
            case 1 -> {
                color=tint(v,.052);plane(p,r.scale(.78),u.scale(.78));
                color=tint(v,.128);plane(p,r.scale(.48),u.scale(.48));
                color=tint(v,.23);plane(p,r.scale(.29),u.scale(.29));
            }
            case 3 -> {
                plane(p,r.scale(1.55),u.scale(.17));plane(p,r.scale(.17),u.scale(1.55));
                plane(p,r.scale(.42),u.scale(.42));
            }
            case 4 -> plane(p,r.scale(.96),u.scale(.96));
            case 5 -> {plane(p,r,u.scale(.67));plane(p,r.scale(.67),u);}
            default -> plane(p,r,u);
        }
    }
    @Override public void emit(VfxClip.Track track,VfxClip.Mode mode,VfxClip.Op op,float[] v){
        if(vertices>=limit||v[3]<.001f)return;
        color=tint(v,mode==VfxClip.Mode.LIGHT?1.14:1);
        switch(op){
            case TRIANGLE -> quad(pos(v,4),pos(v,7),pos(v,10),pos(v,10));
            case QUAD -> quad(pos(v,4),pos(v,7),pos(v,10),pos(v,13));
            case BOX -> box(v);
            case TUBE -> tube(pos(v,4),pos(v,7),v[10],Math.min(12,(int)v[11]),v[12]);
            case STRIP -> strip(pos(v,4),pos(v,7),v[10]);
            case BILLBOARD -> billboard(v);
            case DISTORT -> { /* The vanilla pass has no scene color sampler. The expanding ring remains visible. */ }
        }
    }
}
