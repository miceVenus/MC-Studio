package dev.entitystudio.client;

import dev.entitystudio.*;
import java.util.*;
import net.minecraft.world.phys.Vec3;

/** Pure JVM checks. Does not launch a game, instantiate an entity or initialize a renderer. */
public final class RuntimeChecks {
    public static void main(String[] args) {
        var def=Definition.resource("catalog/crystal_crab",Definition.class);
        var pose=new RigPose(def,"idle",2.75,Vec3.ZERO,0,null);
        if(pose.solvedBones()!=0)throw new AssertionError("Eager pose");
        pose.socket("$aim");
        if(pose.solvedBones()!=0)throw new AssertionError("Aim should be independent");
        var right=pose.socket("right_claw_tip");
        var expected=def.visual().pieces();
        if(expected.length==0 || pose.solvedBones()!=4)throw new AssertionError("Socket ancestry");
        if(!right.equals(pose.socket("right_claw_tip")) || pose.solvedBones()!=4)
            throw new AssertionError("Cached socket");
        pose.socket("left_claw_tip");
        if(pose.solvedBones()!=7)throw new AssertionError("Shared root");
        var all=new LinkedHashMap<String,double[]>();
        for(var b:def.bones())all.put(b.name(),RigPose.sample(def.clips().get("idle"),b.name(),2.75));
        for(var p:RigPose.joints(def,all).entrySet())
            if(pose.bone(p.getKey()).position().scale(16).distanceTo(p.getValue())>1e-6)
                throw new AssertionError("Lazy bone differs from full solve: "+p.getKey());
        for(int i=0;i<6;i++) {
            var f=new Frame(all.keySet(),def.clips().keySet(),Map.of("crest",List.of("spire_0","spire_1")));
            boolean broken=i%2==0;
            if(broken)f.playAt("slam",15.5).visible("crest",false).deathFlip(false).glow(false);
            if(broken && (f.tick!=15.5 || f.flip!=0 || f.glow || f.hidden.size()!=2))
                throw new AssertionError("Frame controls");
            if(!broken && (f.clip!=null || f.flip!=null || !f.glow || !f.hidden.isEmpty()))
                throw new AssertionError("Frame leakage");
        }
        System.out.println("Pose and frame checks passed on "+all.size()+" bones");
    }
}
