package dev.entitystudio.client;

import dev.entitystudio.*;
import java.util.*;
import net.minecraft.util.Mth;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.phys.*;

/** Per-entity render state only. Never writes position, hitboxes or combat state. */
public final class Procedural {
    public record Node(String kind,String[] bones,String[][] legs,Set<String> states,
        int axis,double weight,double period,double amplitude,double phase,double delay,double bias,
        String clock,boolean bounce,boolean follow_turn,double yaw_limit,double pitch_limit,double[] weights,
        double stride,double[] phases,double lift,boolean adjust_body,double max_step,int bend,
        String body,double[] sole) {}

    private final NavigableMap<Integer,Double> turns=new TreeMap<>();
    private record Floor(int tick,double height) {}
    private final Map<String,Floor> floors=new HashMap<>();
    private int lastTick=-1;
    private double distance,lastX,lastZ;

    void observe(LivingEntity e,float tick,float walk,float pace,float yaw,float pitch,boolean strike,Map<String,Double> q){
        double turn=Mth.wrapDegrees(e.yBodyRot-e.yBodyRotO);
        double speed=Math.hypot(e.getX()-e.xOld,e.getZ()-e.zOld)*20;
        if(lastTick!=e.tickCount){
            double step=Math.hypot(e.getX()-lastX,e.getZ()-lastZ);
            if(lastTick<0 || e.tickCount<lastTick || e.tickCount-lastTick>40 || step>8){
                turns.clear();floors.clear();distance=0;
            }else distance+=step;
            lastX=e.getX();lastZ=e.getZ();lastTick=e.tickCount;
            turns.put(lastTick,turn);
            turns.headMap(lastTick-256).clear();
        }
        q.put("yaw_speed",turn);
        q.put("head_y_rotation",(double)yaw);q.put("head_x_rotation",(double)pitch);
        q.put("life_time",tick/20.0);q.put("ground_speed",speed);
        q.put("modified_distance_moved",distance);
        q.put("limb_swing",(double)walk);q.put("limb_swing_amount",Math.clamp(pace*2.5,0,1));
        q.put("vertical_speed",e.getDeltaMovement().y*20);
        q.put("is_on_ground",e.onGround()?1.0:0.0);q.put("is_moving",pace>.001?1.0:0.0);
        q.put("is_in_water",e.isInWater()?1.0:0.0);q.put("is_attacking",strike?1.0:0.0);
        q.put("is_sprinting",e.isSprinting()?1.0:0.0);q.put("is_sneaking",e.isShiftKeyDown()?1.0:0.0);
        q.put("health",(double)e.getHealth());q.put("max_health",(double)e.getMaxHealth());
        q.put("hurt_time",(double)e.hurtTime);
    }

    private static boolean active(Node n,String state){return n.states().isEmpty()||n.states().contains(state);}
    private static double clamp(double v,double limit){return Math.clamp(v,-limit,limit);}
    private static double get(Map<String,Double> q,String key){return q.getOrDefault(key,0.0);}
    void apply(Definition def,Map<String,double[]> pose,Node[] nodes,double tick,String state,
               Map<String,Double> q,LivingEntity entity){
        if(entity!=null && q.containsKey("yaw_speed"))turns.put(entity.tickCount,q.get("yaw_speed"));
        double amount=Math.clamp(get(q,"limb_swing_amount"),0,1);
        for(Node r:nodes){
            if(!active(r,state) || r.kind().equals("foot_ik"))continue;
            double w=r.weight();
            for(int i=0;i<r.bones().length;i++){
                var dest=pose.get(r.bones()[i]);
                switch(r.kind()){
                    case "look_at" -> {
                        dest[4]+=w*r.weights()[i]*clamp(get(q,"head_y_rotation"),r.yaw_limit());
                        dest[3]+=w*r.weights()[i]*clamp(get(q,"head_x_rotation"),r.pitch_limit());
                    }
                    case "gait" -> {
                        double p=Math.TAU*get(q,"modified_distance_moved")/r.stride()+Math.toRadians(r.phases()[i]);
                        double swing=w*amount*r.amplitude()*Math.sin(p);
                        double lift=w*amount*r.lift()*Math.max(0,Math.cos(p));
                        dest[3]+=swing-lift*.5;
                        pose.get(r.legs()[i][1])[3]+=lift;
                        pose.get(r.legs()[i][2])[3]-=swing+lift*.5;
                    }
                    default -> {
                        boolean walking="walk".equals(r.clock());
                        double delay=i*r.delay();
                        double phase=Math.TAU*((walking?get(q,"limb_swing"):tick)-delay)/r.period()+Math.toRadians(r.phase());
                        double v=r.amplitude()*Math.sin(phase)+r.bias();
                        if(r.bounce())v=Math.abs(v);
                        if(r.follow_turn()){
                            var entry=turns.floorEntry((int)(tick-delay));
                            v+=clamp((entry==null?(turns.isEmpty()?get(q,"yaw_speed"):turns.firstEntry().getValue()):entry.getValue())*1.5,25);
                        }
                        dest[r.axis()]+=v*w*(walking?amount:1);
                    }
                }
            }
        }
        if(q.getOrDefault("is_on_ground",1.0)>.5) for(Node r:nodes)
            if(r.kind().equals("foot_ik")&&active(r,state))feet(def,pose,r,entity,q);
    }

    private double floor(LivingEntity e,String bone,Vec3 point,double limit){
        var old=floors.get(bone);
        if(old!=null&&old.tick()==e.tickCount)return old.height();
        double yaw=Math.toRadians(e.yBodyRot),c=Math.cos(yaw),s=Math.sin(yaw);
        Vec3 pos=e.position().add((point.x*c-point.z*s)/16,0,(point.z*c+point.x*s)/16);
        double radius=(limit+.5)/16;
        var hit=e.level().clip(new ClipContext(pos.add(0,radius,0),pos.add(0,-radius,0),
                ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,e));
        double target=hit.getType()==HitResult.Type.BLOCK?clamp((hit.getLocation().y-pos.y)*16,limit):0;
        if(old!=null && e.tickCount-old.tick()==1)target=old.height()+(target-old.height())*.55;
        floors.put(bone,new Floor(e.tickCount,target));
        return target;
    }
    private static double angle(Vec3 a,Vec3 b){return Math.atan2(a.z-b.z,a.y-b.y);}
    private static double length(Vec3 a,Vec3 b){return Math.hypot(a.z-b.z,a.y-b.y);}
    private record Leg(String[] names,Vec3 h,Vec3 k,Vec3 f,double y,double a,double b,double z) {}
    private void feet(Definition def,Map<String,double[]> pose,Node r,LivingEntity e,Map<String,Double> q){
        var world=RigPose.joints(def,pose);
        List<Leg> legs=new ArrayList<>();
        double total=0,ceiling=Double.POSITIVE_INFINITY;
        for(int i=0;i<r.legs().length;i++){
            var names=r.legs()[i];
            Vec3 h=world.get(names[0]),k=world.get(names[1]),f=world.get(names[2]);
            double a=length(h,k),b=length(k,f),z=f.z-h.z;
            if(Math.min(a,b)<1e-5)continue;
            String key="floor."+names[2];
            double rise=e==null||q.containsKey(key)?clamp(get(q,key),r.max_step()):floor(e,names[2],f,r.max_step());
            double y=rise+Math.max(r.sole()[i],f.y);
            total+=rise;
            ceiling=Math.min(ceiling,y+Math.sqrt(Math.max(0,(a+b)*(a+b)-z*z))-h.y);
            legs.add(new Leg(names,h,k,f,y,a,b,z));
        }
        if(legs.isEmpty())return;
        double dy=r.adjust_body()?clamp(Math.min(total/legs.size(),ceiling),r.max_step()):0;
        pose.get(r.body())[1]+=dy*r.weight();
        for(Leg l:legs){
            double down=l.h.y+dy-l.y;
            double bend=r.bend()*Math.acos(clamp((down*down+l.z*l.z-l.a*l.a-l.b*l.b)/(2*l.a*l.b),1));
            double upper=Math.atan2(-l.z,down)-Math.atan2(l.b*Math.sin(bend),l.a+l.b*Math.cos(bend));
            double dh=r.weight()*Mth.wrapDegrees(Math.toDegrees(upper-angle(l.h,l.k)));
            double dk=r.weight()*Mth.wrapDegrees(Math.toDegrees(bend-angle(l.k,l.f)+angle(l.h,l.k)));
            pose.get(l.names[0])[3]+=dh;
            pose.get(l.names[1])[3]+=dk;
            pose.get(l.names[2])[3]-=dh+dk;
        }
    }
}
