package dev.entitystudio.client;

import dev.entitystudio.*;
import java.util.*;
import net.minecraft.client.model.geom.ModelPart;
import net.minecraft.world.entity.LivingEntity;

/** Client-thread controller. The host decides when gameplay events happen. No entity is held strongly. */
public final class Motion {
    public record Layer(String clip,double weight,double speed,String mode,String clock,
                        Set<String> mask,double[] look,double[] offset,double[] scale) {}
    public record Edge(String from,String on,String to,int fade) {}
    public record Graph(String initial,Map<String,List<Layer>> states,List<Edge> transitions,Procedural.Node[] procedures) {}
    private static final Map<LivingEntity,Map<Definition,Motion>> INSTANCES=new WeakHashMap<>();
    private static final double[] REST={0,0,0,0,0,0,1,1,1};
    private static final float DEG=(float)(Math.PI/180);
    private final Definition def;
    private final Graph graph;
    private final Procedural engine=new Procedural();
    final Map<String,Double> queries=new HashMap<>();
    private final Map<String,Double> overrides=new HashMap<>();
    private long version;
    long version(){return version;}
    public void input(String key,double value){
        if(!Double.isFinite(value))throw new IllegalArgumentException("Invalid input");
        if(!Objects.equals(overrides.put(key,value),value))version++;
    }
    public void clearInputs(){version++;queries.keySet().removeAll(overrides.keySet());overrides.clear();}
    private String state,solo;
    private double start,fade,lastYaw,lastPitch;
    private Map<String,double[]> from;
    private boolean walking,attacking,hurt,automatic=true;

    public Motion(Definition def,Graph graph) {
        this.def=def;
        this.graph=graph;
        state=graph==null?null:graph.initial();
    }
    public static Motion of(LivingEntity mob,Definition def,Graph graph) {
        return INSTANCES.computeIfAbsent(mob,k->new IdentityHashMap<>())
                .computeIfAbsent(def,k->new Motion(k,graph));
    }
    public String state(){return state;}
    public void automatic(boolean enabled){if(enabled!=automatic)version++;automatic=enabled;}
    /** Manual one-shot or looping clip, cleared by resume() or by a graph transition. */
    public void play(String name,double tick) {
        if(!def.clips().containsKey(name))throw new IllegalArgumentException("Unknown animation "+name);
        version++;
        solo=name; start=tick; fade=0; from=null;
    }
    public void resume(double tick){version++;solo=null;start=tick;fade=0;from=null;}
    public boolean fire(String trigger,double tick) {
        if(graph==null) return false;
        for(String key:List.of(state,"*")) for(Edge edge:graph.transitions()) {
            if(key.equals(edge.from()) && trigger.equals(edge.on())) {
                from=edge.fade()==0?null:layers(tick,lastYaw,lastPitch);
                version++;
                state=edge.to();start=tick;fade=edge.fade();solo=null;
                return true;
            }
        }
        return false;
    }
    /** Evaluate the same pixel, degree and scale deltas as the offline inspector. */
    public Map<String,double[]> pose(double tick,double yaw,double pitch) {
        var result=layers(tick,yaw,pitch);
        if(graph!=null && solo==null && graph.procedures()!=null)
            engine.apply(def,result,graph.procedures(),tick,state,queries,null);
        return result;
    }
    private Map<String,double[]> layers(double tick,double yaw,double pitch) {
        queries.put("head_y_rotation",yaw);
        queries.put("head_x_rotation",pitch);
        queries.put("life_time",tick/20);
        queries.putAll(overrides);
        double age=Math.max(0,tick-start);
        Map<String,double[]> result=new LinkedHashMap<>();
        for(var bone:def.bones()) result.put(bone.name(),solo==null?REST.clone():
                RigPose.sample(def.clips().get(solo),bone.name(),age,queries));
        if(solo!=null || graph==null) return result;
        for(Layer layer:graph.states().get(state)){
            double t=("global".equals(layer.clock())?tick:age)*layer.speed();
            var clip=layer.clip()==null?null:def.clips().get(layer.clip());
            for(String bone:layer.mask()){
                var sample=clip==null?REST.clone():RigPose.sample(clip,bone,t,queries);
                var dest=result.get(bone);
                for(int i=0;i<6;i++) sample[i]+=layer.offset()[i];
                sample[4]+=yaw*layer.look()[0];
                sample[3]+=pitch*layer.look()[1];
                for(int i=6;i<9;i++) sample[i]*=layer.scale()[i-6];
                boolean replace="override".equals(layer.mode());
                for(int i=0;i<9;i++) {
                    dest[i]+=layer.weight()*(sample[i]-(replace?dest[i]:REST[i]));
                    if(i>=6) dest[i]=Math.max(.0001,dest[i]);
                }
            }
        }
        if(from!=null && age<fade){
            double f=age/fade;
            result.forEach((bone,v)->{
                double[] a=from.get(bone);
                for(int i=0;i<v.length;i++) v[i]=a[i]+(v[i]-a[i])*f;
            });
        }
        return result;
    }
    void observe(LivingEntity e,float time,float walk,float pace,float yaw,float pitch,boolean strike) {
        queries.clear();
        engine.observe(e,time,walk,pace,yaw,pitch,strike,queries);
        queries.putAll(overrides);
    }
    boolean apply(LivingEntity e,Map<String,ModelPart> rig,float time,float walk,float pace,float yaw,float pitch,boolean strike) {
        observe(e,time,walk,pace,yaw,pitch,strike);
        if(graph==null && solo==null) return false;
        lastYaw=yaw;lastPitch=pitch;
        if(automatic && solo==null) {
            boolean move=pace>.025f,hit=e.hurtTime>0;
            if(move!=walking)fire(move?"move":"stop",time);
            if((hurt&&!hit)||(attacking&&!strike&&!hit))fire("recover",time);
            if(strike&&!attacking&&!hit)fire("attack",time);
            if(hit&&!hurt)fire("hurt",time);
            walking=move;attacking=strike;hurt=hit;
        }
        var result=layers(time,yaw,pitch);
        if(graph!=null && solo==null && graph.procedures()!=null)
            engine.apply(def,result,graph.procedures(),time,state,queries,e);
        result.forEach((bone,v)->{
            var p=rig.get(bone);
            p.x+=v[0];p.y-=v[1];p.z-=v[2];
            p.xRot+=DEG*v[3];p.yRot-=DEG*v[4];p.zRot-=DEG*v[5];
            p.xScale=(float)v[6];p.yScale=(float)v[7];p.zScale=(float)v[8];
        });
        return true;
    }
}
