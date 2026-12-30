package dev.entitystudio.client;

import dev.entitystudio.*;
import java.util.*;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.AABB;

/** Pure JVM checks. Does not launch a game, instantiate an entity or initialize a renderer. */
public final class RuntimeChecks {
    private static String trace(Definition def) {
        var box = new AABB(-.3, 0, -.3, .3, 1.8, .3);
        var a = new Vec3(-2,1,0);
        var b = new Vec3(2,1,0);
        double t = CombatTrace.firstContact(a,b,.2,box,box).orElseThrow();
        if (Math.abs(t-.375)>1e-8) throw new AssertionError("Swept entry "+t);
        if (CombatTrace.firstContact(a,b,.2,box,box.move(4,0,0)).isPresent())
            throw new AssertionError("Moving victim was missed");
        var corner = new Vec3(.49,1,.49);
        if (CombatTrace.firstContact(corner,corner,.2,box,box).isPresent())
            throw new AssertionError("Inflated corner false positive");
        java.util.function.DoubleFunction<RigPose> moving = time -> new RigPose(def,"tidal_crush",time,
                new Vec3(0,0,(time-20)*.75),(float)((time-20)*15),null);
        var end = moving.apply(24);
        var history = end.region("dive",moving).orElseThrow();
        var frozen = end.region("dive").orElseThrow();
        Vec3 tip = moving.apply(20).socket("right_claw_tip").position();
        if (history.path().size()!=21 || !tip.equals(history.path().getFirst())
                || Math.abs(tip.distanceTo(frozen.path().getFirst())-1.9689686)>.00001)
            throw new AssertionError("History drift against the Python trace");
        AABB probe = new AABB(tip,tip).inflate(.04);
        if (!CombatTrace.test(end,"dive",CombatTrace.Policy.SWEPT,moving,u->probe,null)
                || CombatTrace.test(end,"dive",CombatTrace.Policy.LEGACY,null,u->probe,null))
            throw new AssertionError("Moving vs fixed root");
        if (CombatTrace.test(end,"dive",CombatTrace.Policy.CUSTOM,moving,u->probe,(r,p)->false))
            throw new AssertionError("Host policy ignored");
        try {
            end.region("dive",u->end);
            throw new AssertionError("Wrong clock accepted");
        } catch (IllegalArgumentException expected) { /* expected */ }
        var slam=new RigPose(def,"slam",16,Vec3.ZERO,45,null);
        for (String name : List.of("crushing_claw","landing","weak_point","spray_axis")) {
            var r=slam.region(name).orElseThrow();
            Vec3 p=r.anchor().position();
            if (!CombatTrace.intersects(r,new AABB(p,p).inflate(.05))
                    || CombatTrace.intersects(r,box.move(50,0,50))) throw new AssertionError(name);
        }
        var record = new CombatRecorder(def.id(),def.revision(),"tidal_crush","jvm-probe",7,
                "minecraft:overworld",1000);
        record.markSynthetic();
        for (int i=20;i<=24;i++) {
            var pose=moving.apply(i);
            record.root(i,pose.socket("$root").position(),(i-20)*15,null);
            record.player(i,"probe",probe);
            record.socket(i,"right_claw_tip",pose.socket("right_claw_tip").position());
            record.bone(i,"claw_right",pose.bone("claw_right").position());
        }
        record.region(24,"dive",history);
        record.vfx(24,"right_claw_tip",end.socket("right_claw_tip").position(),true);
        record.hit(24,"probe","rejected",null);
        return record.json();
    }

    public static void main(String[] args) throws java.io.IOException {
        var observed=new ArrayList<Frame.Draw>();
        var draw=new Frame(Set.of(),Set.of("prism"),Map.of()).playAt("prism",96.25).onBaseDraw(observed::add);
        if(!observed.isEmpty())throw new AssertionError("A pose request is not a draw");
        draw.reusePose(96);
        draw.submitted(2,123);
        draw.submitted(0,456);
        if(!observed.equals(List.of(new Frame.Draw(2,"prism",96.0,123,true))))
            throw new AssertionError("LOD or cached pose mismatch");
        new Frame(Set.of(),Set.of(),Map.of()).onBaseDraw(observed::add).submitted(0,12);
        if(!observed.getLast().equals(new Frame.Draw(0,null,null,12,false)))
            throw new AssertionError("Automatic motion leaked the previous frame");
        var def=Definition.resource("catalog/crystal_crab",Definition.class);
        String capture = trace(def);
        if (args.length==1) java.nio.file.Files.writeString(java.nio.file.Path.of(args[0]),capture);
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
