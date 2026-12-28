package studio.embed;

import java.util.ArrayList;
import java.util.List;

/** Horizontal, depth-tested world geometry. Yaw zero points along +Z; angles in degrees. */
public final class Telegraph {
    @FunctionalInterface public interface Vertex {
        void at(double x,double y,double z,int argb);
        default void at(double x,double z,int argb){at(x,0,z,argb);}
    }
    @FunctionalInterface public interface Shape {void draw(double progress,Vertex out);}
    private static void positive(double n){
        if(!(n>0 && Double.isFinite(n)))throw new IllegalArgumentException("Expected positive dimension");
    }
    private static int tint(int color,int alpha){return (color&0xffffff)|(alpha<<24);}
    // Keep translucent rims, fills and the countdown at distinct depths.
    private static Vertex above(Vertex out,double dy){return (x,y,z,c)->out.at(x,y+dy,z,c);}
    private static void band(Vertex v,double x,double z,double in,double out,double from,double arc,int c){
        if(out<=in)return;
        int count=Math.max(3,(int)Math.ceil(64*arc/(2*Math.PI)));
        for(int i=0;i<count;i++){
            double a=from+arc*i/count,b=from+arc*(i+1)/count;
            double ax=Math.sin(a),az=Math.cos(a),bx=Math.sin(b),bz=Math.cos(b);
            v.at(x+in*ax,z+in*az,c);v.at(x+out*ax,z+out*az,c);
            v.at(x+out*bx,z+out*bz,c);v.at(x+in*bx,z+in*bz,c);
        }
    }
    private static Shape arc(double x,double z,double in,double out,double yaw,double degrees,int rgb){
        positive(out);positive(degrees);
        if(!Double.isFinite(yaw)||!(in>=0 && in<out)||degrees>360)throw new IllegalArgumentException("Invalid arc");
        double start=Math.toRadians(yaw-degrees*.5),span=Math.toRadians(degrees);
        double edge=Math.min(.125,(out-in)*.18);
        return (progress,v)->{
            double p=Math.clamp(progress,0,1),r=out-(out-in)*p;
            band(v,x,z,in,out,start,span,tint(rgb,(int)(62+58*p)));
            band(above(v,.006),x,z,out-1.42*edge,out,start,span,0xcb1b152a);
            band(above(v,.012),x,z,out-1.10*edge,out-.28*edge,start,span,tint(rgb,255));
            if(in>0)band(above(v,.012),x,z,in,in+edge,start,span,tint(rgb,238));
            band(above(v,.018),x,z,Math.max(in,r-edge*.65),r,start,span,0xe8fff1c5);
        };
    }
    public static Shape circle(double radius,int rgb){return ring(0,radius,rgb);}
    public static Shape ring(double inner,double outer,int rgb){return arc(0,0,inner,outer,0,360,rgb);}
    /** Convert Entity.getYRot() in degrees once. Minecraft +90 faces -X. */
    public static double fromMinecraftYaw(double yRot){
        if(!Double.isFinite(yRot))throw new IllegalArgumentException("Invalid Minecraft yaw");
        return -yRot;
    }
    /**
     * Reach in blocks, yaw and opening in degrees. The center points along (+sin yaw, +cos yaw) in XZ.
     * For a Minecraft entity pass fromMinecraftYaw(entity.getYRot()) or -entity.getYRot().
     */
    public static Shape sector(double reach,double yaw,double degrees,int rgb){return arc(0,0,0,reach,yaw,degrees,rgb);}
    private static void rect(Vertex v,double x,double z,double w,double h,int c){
        v.at(x,z,c);v.at(x+w,z,c);v.at(x+w,z+h,c);v.at(x,z+h,c);
    }
    public static Shape rectangle(double width,double length,double yaw,int rgb){
        positive(width);positive(length);
        if(!Double.isFinite(yaw))throw new IllegalArgumentException("Invalid rotation");
        double sin=Math.sin(Math.toRadians(yaw)),cos=Math.cos(Math.toRadians(yaw));
        return (p,out)->{
            Vertex v=(x,y,z,c)->out.at(x*cos+z*sin,y,z*cos-x*sin,c);
            double w=width*.5,l=length*.5,b=Math.min(.095,Math.min(w,l)*.2);
            rect(v,-w,-l,width,length,tint(rgb,94));
            v=above(v,.006);
            rect(v,-w,-l,b*1.5,length,0xcb1b152a);rect(v,w-1.5*b,-l,b*1.5,length,0xcb1b152a);
            rect(v,-w,-l,width,b*1.5,0xcb1b152a);rect(v,-w,l-1.5*b,width,b*1.5,0xcb1b152a);
            v=above(v,.006);
            rect(v,-w,-l,b,length,tint(rgb,240));rect(v,w-b,-l,b,length,tint(rgb,240));
            rect(v,-w,-l,width,b,tint(rgb,240));rect(v,-w,l-b,width,b,tint(rgb,240));
            rect(above(v,.006),-w,-l+(length-b)*p,width,b,0xeefff1c5);
        };
    }
    public static Shape cross(double width,double length,double yaw,int rgb){
        var a=rectangle(width,length,yaw,rgb);var b=rectangle(width,length,yaw+90,rgb);
        return (p,v)->{a.draw(p,v);b.draw(p,v);};
    }
    /** Only the enabled petal slots contribute geometry. Replace this shape on a server mask update. */
    public static Shape flower(double core,double radius,double offset,int mask,int center,int... colors){
        positive(radius);positive(offset);
        if(colors.length<1||colors.length>31)throw new IllegalArgumentException("Use 1 to 31 petals");
        List<Shape> parts=new ArrayList<>();
        parts.add(circle(core,center));
        for(int i=0;i<colors.length;i++)if((mask&(1<<i))!=0){
            double angle=i*Math.PI*2/colors.length;
            parts.add(arc(Math.sin(angle)*offset,-Math.cos(angle)*offset,0,radius,0,360,colors[i]));
        }
        return (p,out)->{for(Shape part:parts)part.draw(p,out);};
    }
    private Telegraph(){}
}
