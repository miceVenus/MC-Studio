package dev.entitystudio;

import java.util.*;
import java.util.function.DoubleFunction;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.AABB;

/**
 * A pose query with a per-instance lazy bone cache. It depends only on authored data and both client and server have it.
 * Anchor positions are world blocks. Basis vectors are unit directions. Time is in authored ticks.
 */
public final class RigPose {
    public record Anchor(Vec3 position,Vec3 right,Vec3 up,Vec3 forward) {
        public Vec3 vector(Vec3 v) {
            return right.scale(v.x).add(up.scale(v.y)).add(forward.scale(v.z));
        }
        public Vec3 local(Vec3 point) {
            Vec3 v=point.subtract(position);
            return new Vec3(v.dot(right),v.dot(up),v.dot(forward));
        }
        public Vec3 offsetPixels(double x,double y,double z) {
            return position.add(vector(new Vec3(x,y,z)).scale(1.0/16));
        }
        private Anchor rigid() {
            Vec3 f=unit(forward),r=unit(up.cross(f));
            return new Anchor(position,r,unit(f.cross(r)),f);
        }
        private static Vec3 unit(Vec3 v){return v.scale(1/v.length());}
        private Anchor child(Vec3 p,Vec3 angles) {
            double x=Math.toRadians(angles.x), y=Math.toRadians(angles.y), z=Math.toRadians(angles.z);
            double a=Math.sin(x),b=Math.sin(y),c=Math.sin(z),u=Math.cos(x),v=Math.cos(y),w=Math.cos(z);
            return new Anchor(offsetPixels(p.x,p.y,p.z),
                    vector(new Vec3(v*w,v*c,-b)),
                    vector(new Vec3(w*b*a-c*u,c*b*a+w*u,v*a)),
                    vector(new Vec3(w*b*u+c*a,c*b*u-w*a,v*u)));
        }
    }
    private final Definition def;
    private final String clip;
    private final double tick;
    private final float attackRadius;
    private final Anchor root,aim;
    private final Map<String,Anchor> bones=new HashMap<>();
    private final Map<String,Definition.Bone> index;
    private final Definition.Clip animation;
    private final double walk,stride;

    // Definitions outlive individual poses. An array key has identity semantics and may be collected on reload.
    private static final Map<Definition.Bone[],Map<String,Definition.Bone>> INDICES =
            Collections.synchronizedMap(new WeakHashMap<>());
    private static Map<String,Definition.Bone> index(Definition.Bone[] array) {
        var result=new HashMap<String,Definition.Bone>();
        for(var b:array) result.put(b.name(),b);
        return Map.copyOf(result);
    }

    private static Vec3 read(float[] v) {return new Vec3(v[0],v[1],v[2]);}

    /** Local joint positions in model pixels for a blended, scaled pose. */
    public static Map<String,Vec3> joints(Definition def,Map<String,double[]> deltas) {
        var base=new Anchor(Vec3.ZERO,new Vec3(1,0,0),new Vec3(0,1,0),new Vec3(0,0,1));
        Map<String,Anchor> world=new HashMap<>();
        Map<String,Vec3> positions=new HashMap<>();
        for(var bone:def.bones()){
            var parent=bone.parent()==null?base:world.get(bone.parent());
            double[] d=deltas.get(bone.name());
            var joint=parent.child(read(bone.pivot()).add(d[0],d[1],d[2]),read(bone.rotate()).add(d[3],d[4],d[5]));
            world.put(bone.name(),new Anchor(joint.position,joint.right.scale(d[6]),joint.up.scale(d[7]),joint.forward.scale(d[8])));
            positions.put(bone.name(),joint.position.scale(16));
        }
        return positions;
    }

    public RigPose(Definition def,String clip,double tick,Vec3 feet,float yaw,Vec3 center) {
        this(def,clip,tick,feet,yaw,center,0,0,def.attack().radius());
    }
    RigPose(Definition def,String clip,double tick,Vec3 feet,float yaw,Vec3 center,double walk,double stride,float attackRadius) {
        this.def=def;
        this.attackRadius=attackRadius;
        this.clip=clip;
        this.tick=tick;
        double angle=Math.toRadians(yaw);
        root=new Anchor(feet,new Vec3(Math.cos(angle),0,Math.sin(angle)),new Vec3(0,1,0),
                          new Vec3(-Math.sin(angle),0,Math.cos(angle)));
        aim=new Anchor(center==null?feet.add(root.forward.scale(def.attack().reach())):center,
                       root.right,root.up,root.forward);
        animation=Objects.requireNonNull(def.clips().get(clip),"Unknown clip "+clip);
        index=INDICES.computeIfAbsent(def.bones(),RigPose::index);
        this.walk=walk;
        this.stride=stride;
    }
    public int solvedBones(){return bones.size();}
    public Anchor bone(String id) {
        var cached=bones.get(id);
        if(cached!=null)return cached;
        var bone=Objects.requireNonNull(index.get(id),"Unknown bone "+id);
        Anchor parent=bone.parent()==null?root:bone(bone.parent());
        return solve(bone,parent);
    }
    private Anchor solve(Definition.Bone bone,Anchor parent) {
            var key=sample(animation,bone.name(),tick);
            if (stride>0) {
                var other=sample(def.clips().get("walk"),bone.name(),walk);
                for (int k=0;k<9;k++) key[k]+=stride*(other[k]-key[k]);
            }
            var p=read(bone.pivot()).add(key[0],key[1],key[2]);
            var r=read(bone.rotate()).add(key[3],key[4],key[5]);
            var a=parent.child(p,r);
            Anchor value=new Anchor(a.position,a.right.scale(key[6]),a.up.scale(key[7]),a.forward.scale(key[8]));
            bones.put(bone.name(),value);
            return value;
    }
    private static final double[] REST={0,0,0,0,0,0,1,1,1};
    public static double[] sample(Definition.Clip animation,String bone,double t) {
        return sample(animation,bone,t,Map.of());
    }
    public static double[] sample(Definition.Clip animation,String bone,double t,Map<String,Double> queries) {
        t=Math.max(0,t);
        t=animation.loop()?t%animation.length():Math.min(t,animation.length());
        var frames=animation.tracks().get(bone);
        if (frames==null) return REST.clone();
        int lo=0,hi=frames.length-1;
        while (lo<hi) {
            int mid=(lo+hi+1)>>>1;
            if (frames[mid][0]<=t) lo=mid;
            else hi=mid-1;
        }
        float[] a=frames[lo],b=frames[Math.min(frames.length-1,lo+1)];
        double u=a==b?0:Math.clamp((t-a[0])/(b[0]-a[0]),0,1);
        if(!"linear".equals(animation.curve())) u=u*u*(3-2*u);
        double[] result=REST.clone();
        for (int i=0;i<a.length-1;i++) result[i]=a[i+1]+u*((double)b[i+1]-a[i+1]);
        if(animation.drivers()!=null) Molang.apply(animation.drivers().get(bone),result,t,queries);
        return result;
    }
    public String clip(){return clip;}
    public double tick(){return tick;}
    public Anchor socket(String name) {
        if (name.equals("$root")) return root;
        if (name.equals("$aim")) return aim;
        Definition.Socket s=Objects.requireNonNull(def.sockets().get(name),"Unknown socket "+name);
        return bone(s.bone()).child(read(s.offset()),read(s.rotate())).rigid();
    }
    public record Region(Definition.Volume spec,Anchor anchor,List<Vec3> path) {
        public AABB bounds() {
            var box=new AABB(anchor.position,anchor.position);
            for (var p:path) box=box.minmax(new AABB(p,p));
            double extent=spec.radius()+spec.height()*.5+spec.length();
            if (spec.size()!=null) extent+=read(spec.size()).length()*.5;
            return box.inflate(extent/16+1e-5);
        }
        /** Point policy for an extra attack or local weak zone. All dimensions in definitions are pixels. */
        public boolean contains(Vec3 world) {
            Vec3 p=anchor.local(world).scale(16);
            double radius=spec.radius()+.000016;
            double r2=radius*radius;
            return switch(spec.kind()) {
                case "box" -> Math.abs(p.x)<=spec.size()[0]*.5+.000016 &&
                              Math.abs(p.y)<=spec.size()[1]*.5+.000016 &&
                              Math.abs(p.z)<=spec.size()[2]*.5+.000016;
                case "sphere" -> p.lengthSqr()<=r2;
                case "capsule","ray" -> p.distanceToSqr(0,0,Math.clamp(p.z,0,spec.length()))<=r2;
                case "sweep" -> swept(world,r2/256);
                case "cylinder","sector" -> Math.abs(p.y)<=spec.height()*.5+.000016 &&
                        p.horizontalDistanceSqr()<=r2 && (spec.kind().equals("cylinder") ||
                        Math.abs(Math.toDegrees(Math.atan2(p.x,p.z)))<=spec.angle()*.5+.000001);
                default -> throw new IllegalStateException("Unsupported shape "+spec.kind());
            };
        }
        private boolean swept(Vec3 p,double limit) {
            if (anchor.position.distanceToSqr(p)<=limit) return true;
            for (int i=1;i<path.size();i++) {
                Vec3 from=path.get(i-1),axis=path.get(i).subtract(from);
                double f=Math.clamp(p.subtract(from).dot(axis)/Math.max(axis.lengthSqr(),1e-16),0,1);
                if (p.distanceToSqr(from.add(axis.scale(f)))<=limit) return true;
            }
            return false;
        }
    }
    /** A sweep is a union of capsules along a sub-tick polyline at the current entity transform. */
    public Optional<Region> region(String name) {
        return region(name,null);
    }
    /** Supply historical world poses at authored ticks for a moving cast. No entity mutation. */
    public Optional<Region> region(String name, DoubleFunction<RigPose> history) {
        var shape=Objects.requireNonNull(def.volumes().get(name),"Unknown region "+name).atRadius(attackRadius);
        if (!shape.active(clip,tick)) return Optional.empty();
        var end=socket(shape.socket());
        var path=new ArrayList<Vec3>();
        if (shape.kind().equals("sweep")) {
            double start=Math.max(shape.start()==null?0:shape.start(),tick-shape.history());
            int steps=(int)Math.ceil((tick-start)*shape.samples());
            float yaw=(float)Math.toDegrees(Math.atan2(-root.forward.x,root.forward.z));
            for(int i=0;i<steps;i++) {
                double t=start+(tick-start)*i/steps;
                var frame=history==null ? new RigPose(def,clip,t,root.position,yaw,aim.position)
                                        : Objects.requireNonNull(history.apply(t),"Missing historical pose");
                if (frame.def!=def || !clip.equals(frame.clip) || !Double.isFinite(frame.tick)
                        || Math.abs(frame.tick-t)>1e-6)
                    throw new IllegalArgumentException("Mismatched definition, clip or authored tick");
                path.add(frame.socket(shape.socket()).position);
            }
            path.add(end.position);
        }
        return Optional.of(new Region(shape,end,List.copyOf(path)));
    }
}
