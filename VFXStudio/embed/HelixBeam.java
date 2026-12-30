package studio.embed;

import java.io.*;
import java.util.*;
import java.util.function.Function;

/** World-space geometry, reusable in headless Java and on the client. Skill ticks, blocks and radians. */
public final class HelixBeam {
    public record Point(double x, double y, double z) {
        public Point {
            if (!Double.isFinite(x) || !Double.isFinite(y) || !Double.isFinite(z))
                throw new IllegalArgumentException("Non-finite beam point");
        }
        Point add(Point p) { return new Point(x+p.x,y+p.y,z+p.z); }
        Point scale(double k) { return new Point(x*k,y*k,z*k); }
        Point sub(Point p) { return new Point(x-p.x,y-p.y,z-p.z); }
        Point along(Point p,double t) { return add(p.sub(this).scale(t)); }
        Point cross(Point p) { return new Point(y*p.z-z*p.y,z*p.x-x*p.z,x*p.y-y*p.x); }
        double length() { return Math.sqrt(x*x+y*y+z*z); }
        Point unit() { double n=length(); return n<1e-10 ? new Point(0,0,0) : scale(1/n); }
        Point right() { return Math.hypot(x,z)>1e-7 ? new Point(z,0,-x).unit() : new Point(1,0,0); }
    }
    public enum Layer { WARNING, CORE, DECORATION, AFTERGLOW, FEEDER }
    public static final int TUBE_VERTICES=72;
    @FunctionalInterface public interface Sink {
        void line(Layer layer, Point a, Point b, double width, int argb);
    }
    private record Curve(double[] times,double[] values) {
        double at(double t) {
            int i=Arrays.binarySearch(times,t);
            if(i>=0)return values[i];
            i=-i-1;
            if(i==0)return values[0];
            if(i==times.length)return values[i-1];
            double u=(t-times[i-1])/(times[i]-times[i-1]);
            return values[i-1]+(values[i]-values[i-1])*u;
        }
        double integral(double t) {
            double x=Math.min(0,t),end=Math.max(0,t),sum=0;
            for(double y:times) if(y>x && y<end){
                sum+=(at(x)+at(y))*(y-x)*.5;
                x=y;
            }
            sum+=(at(x)+at(end))*(end-x)*.5;
            return t>=0?sum:-sum;
        }
    }
    public final List<String> bindings;
    public final int start,focus,fire,end,stop;
    private final double pitch,phase,spacing;
    private final boolean halo;
    private enum Geometry { HELIX_BEAM, BEAM, HELIX }
    private final Geometry geometry;
    private final Curve[] curves=new Curve[17];

    private static double finite(DataInputStream in) throws IOException {
        double x=in.readDouble();
        if(!Double.isFinite(x))throw new IOException("Invalid beam number");
        return x;
    }
    private HelixBeam(DataInputStream in,String id) throws IOException {
        if(in.readInt()!=0x48425831 || !in.readUTF().equals(id))throw new IOException("Wrong HBX1 resource");
        start=in.readInt();focus=in.readInt();fire=in.readInt();end=in.readInt();stop=in.readInt();
        if(!(0<=start && start<=focus && focus<fire && fire<end && end<stop && stop<=20000))
            throw new IOException("Invalid beam timing");
        pitch=finite(in);phase=finite(in);spacing=finite(in);
        int flags=in.readUnsignedByte();
        halo=(flags&1)!=0;
        if((flags>>1)>=Geometry.values().length)throw new IOException("Invalid beam geometry");
        geometry=Geometry.values()[flags>>1];
        int count=in.readUnsignedByte();
        if(count<2||count>34||spacing<.05||spacing>8)throw new IOException("Invalid beam inputs");
        var names=new ArrayList<String>();
        for(int i=0;i<count;i++)names.add(in.readUTF());
        bindings=List.copyOf(names);
        // Width, radius, angular speed, bend, opacity, then four RGB curves as separate channels.
        for(int k=0;k<curves.length;k++){
            int size=in.readUnsignedByte();
            if(size==0||size>64)throw new IOException("Invalid curve size");
            double[] times=new double[size],values=new double[size];
            for(int i=0;i<size;i++){
                times[i]=finite(in);values[i]=finite(in);
                if(i>0&&times[i]<=times[i-1])throw new IOException("Unsorted curve keys");
            }
            curves[k]=new Curve(times,values);
        }
        if(in.read()!=-1)throw new IOException("Trailing HBX1 data");
    }
    public static HelixBeam load(InputStream input,String id) throws IOException {
        try(var in=new DataInputStream(new BufferedInputStream(input))){return new HelixBeam(in,id);}
    }
    private int rgb(int channel,double dt) {
        int value=0;
        for(int j=0;j<3;j++)value=value<<8 | (int)Math.round(curves[channel+j].at(dt));
        return value;
    }
    private static Point rim(Point at,Point right,Point up,double angle,double r) {
        return at.add(right.scale(r*Math.cos(angle)).add(up.scale(r*Math.sin(angle))));
    }
    private static void line(Sink sink,Layer layer,Point a,Point b,double w,int rgb,double alpha){
        int opacity=(int)Math.round(alpha);
        if(opacity>0&&w>=1e-6&&b.sub(a).length()>=1e-7)sink.line(layer,a,b,w,opacity<<24|rgb);
    }
    /** The host supplies the current clipped target. Never infer damage from visible geometry. */
    public void sample(double t,Function<String,Point> points,Sink sink) {
        if(!Double.isFinite(t))throw new IllegalArgumentException("Non-finite tick");
        if(t<start||t>=stop)return;
        Point a=points.apply(bindings.get(0)),b=points.apply(bindings.get(1));
        double length=b.sub(a).length();
        if(length<1e-6)return;
        Point n=b.sub(a).unit(),right=n.right(),up=n.cross(right).unit();
        double dt=t-fire,fade=Math.min(1,(stop-t)/(stop-end));
        double w=curves[0].at(dt)*fade,r=curves[1].at(dt)*fade,opacity=curves[4].at(dt)*fade;
        int color=rgb(5,dt),other=rgb(8,dt),core=rgb(11,dt),warning=rgb(14,dt);
        if(t>=focus) {
            int count=Math.min(384,(int)Math.ceil(length/spacing));
            double spin=phase+curves[2].integral(dt),bend=curves[3].at(dt);
            Layer primary=t>=end?Layer.AFTERGLOW:Layer.CORE;
            Layer decor=t>=end?Layer.AFTERGLOW:Layer.DECORATION;
            Point x=a;
            // A straight axis needs only one tube per layer. Internal caps would stripe the beam.
            int axes=bend==0?1:count;
            if(t>=fire && geometry==Geometry.HELIX)axes=0;
            for(int i=0;i<axes;i++){
                double u=(i+1.0)/axes;
                Point y=i+1==axes?b:a.along(b,u).add(up.scale(4*bend*u*(1-u)));
                if(t<fire){
                    line(sink,Layer.WARNING,x,y,.13,warning,145*opacity);
                    line(sink,Layer.WARNING,x,y,.037,core,255*opacity);
                } else {
                    if(halo){
                        line(sink,decor,x,y,2.07*w,other,40*opacity);
                        line(sink,decor,x,y,1.36*w,other,144*opacity);
                    }
                    line(sink,primary,x,y,.94*w,core,185*opacity);
                    line(sink,primary,x,y,.59*w,core,255*opacity);
                }
                x=y;
            }
            x=a;
            if(t>=fire && geometry!=Geometry.BEAM)for(int i=0;i<count;i++){
                double u=(i+1.0)/count;
                Point y=i+1==count?b:a.along(b,u).add(up.scale(4*bend*u*(1-u)));
                for(int j=0;j<(geometry==Geometry.HELIX?1:2);j++){
                    double p=spin+pitch*length*i/count+j*Math.PI;
                    double q=spin+pitch*length*(i+1)/count+j*Math.PI;
                    line(sink,decor,rim(x,right,up,p,r),rim(y,right,up,q,r),.18*w,j==0?color:other,239*opacity);
                }
                x=y;
            }
        }
        double charge=Math.clamp((t-start)/(fire-start),0,1);
        int count=bindings.size()-2;
        Layer layer=t>=end?Layer.AFTERGLOW:Layer.FEEDER;
        for(int i=0;i<count;i++){
            Point jaw=points.apply(bindings.get(i+2)),old=jaw;
            for(int j=1;j<=7;j++){
                double u=j/7.0;
                Point at=jaw.along(a.add(n.scale(Math.min(1.1,length))),u);
                Point point=rim(at,right,up,i*Math.TAU/count+t*.14+u*2.6,Math.sin(Math.PI*u)*(.68-.31*charge));
                line(sink,layer,old,point,(.084+charge*.105)*fade,i%2==0?other:color,139*opacity);
                line(sink,layer,old,point,(.029+charge*.06)*fade,core,218*opacity);
                old=point;
            }
        }
    }

    /** Preserve the player's view inside luminous geometry. The pre-fire warning always keeps its alpha. */
    public static int cameraColor(Point eye,Layer layer,Point a,Point b,double width,int color) {
        if(layer==Layer.WARNING)return color;
        Point d=b.sub(a),v=eye.sub(a);
        double u=Math.clamp((v.x*d.x+v.y*d.y+v.z*d.z)/Math.max(1e-16,d.x*d.x+d.y*d.y+d.z*d.z),0,1);
        double k=Math.clamp((v.sub(d.scale(u)).length()-.5*width)/.85,0,1);
        double gain=.055+.945*k*k*(3-2*k);
        return (int)Math.round((color>>>24)*gain)<<24 | (color&0xffffff);
    }

    /** A capped, six-sided tube with a known radius. No particle engine or camera-facing singularity. */
    public static void tube(Point a,Point b,double width,int color,Telegraph.Vertex v) {
        Point d=b.sub(a).unit(),right=d.right().scale(width*.5),up=d.cross(right);
        Point p=a.add(right),q=b.add(right);
        for(int j=1;j<=6;j++){
            double angle=j*Math.PI/3;
            Point delta=right.scale(Math.cos(angle)).add(up.scale(Math.sin(angle)));
            Point u=a.add(delta),w=b.add(delta);
            quad(v,p,u,w,q,color);
            quad(v,a,u,p,a,color);
            quad(v,b,q,w,b,color);
            p=u;q=w;
        }
    }
    private static void quad(Telegraph.Vertex v,Point a,Point b,Point c,Point d,int color){
        v.at(a.x,a.y,a.z,color);v.at(b.x,b.y,b.z,color);v.at(c.x,c.y,c.z,color);v.at(d.x,d.y,d.z,color);
    }
}
