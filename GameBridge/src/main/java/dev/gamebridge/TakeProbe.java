package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.entity.ai.attributes.AttributeModifier;
import net.minecraft.world.entity.ai.attributes.Attributes;
import net.minecraft.world.entity.animal.Sheep;
import net.minecraft.world.item.DyeColor;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.phys.*;
import static dev.gamebridge.Jsons.*;

/** A bounded recording in a disposable flat lab. Only the explicit sheep fixture can deal test damage. */
final class TakeProbe {
    private static final ResourceLocation ANCHOR=ResourceLocation.fromNamespaceAndPath("gamebridge","take_anchor");
    private boolean anchored;
    private final Lab lab;
    private final LivingEntity subject;
    private final String scope,cast,kind;
    private final long start;
    private final int last,wallAt;
    private final Map<Integer,Vec3> moves=new HashMap<>();
    private final List<BlockPos> wall=new ArrayList<>();
    private final Calibration calibration;
    private final LayoutRange range;
    private int samples;
    private boolean enabled=true;
    private String failed;

    TakeProbe(Lab lab,JsonObject args) throws Exception {
        this.lab=lab;
        check(lab.trace.active() && lab.level.getServer().tickRateManager().isFrozen(),"Use a trace and frozen lab");
        check("benchmark".equals(opt(WorldSetup.config(lab.bridge),"preset","")) && ORIGIN.equals(HOME)
                && lab.level==lab.level.getServer().overworld(),"Takes require a disposable benchmark arena");
        scope=lab.trace.scope;
        subject=(LivingEntity)lab.find(label(args,"id"));
        check(subject!=lab.observer && subject.isAlive(),"Expected a living subject");
        cast=label(args,"cast");
        kind=str(args,"kind");
        check(Set.of("material","combat","performance").contains(kind),"Unknown take kind");
        check(!kind.equals("combat") || lab.observer.gameMode.getGameModeForPlayer()==GameType.SURVIVAL,
                "Combat takes require survival");
        check(!kind.equals("material") || lab.observer.isSpectator(),"Material takes require spectator");
        start=lab.level.getGameTime();
        last=integer(args,"last",1,36000,151);
        wallAt=integer(args,"wallAt",-1,last,-1);
        if(args.has("range")){
            check(kind.equals("combat") && flag(args,"fixture",false) && !args.has("moves") && !args.has("wall"),
                    "Range probes require a stationary combat calibration");
            range=new LayoutRange(lab,args.getAsJsonObject("range"),subject,wallAt);
            wall.addAll(range.patch.keySet());
        }else range=null;
        if(args.has("wall")){
            for(var cell:args.getAsJsonArray("wall")){
                var p=Arena.at(obj("cell",cell),"cell");
                check(!wall.contains(p) && wall.size()<128 && lab.level.isEmptyBlock(p),"Invalid or occupied wall cell");
                wall.add(p);
            }
        }
        check((wallAt>=0)==!wall.isEmpty(),"Provide wallAt together with wall");
        if(args.has("moves")) for(var el:args.getAsJsonArray("moves")){
            var m=el.getAsJsonObject();
            int t=integer(m,"at",1,last,-1);
            var p=xyz(m,"pos",21);
            check(t>0 && p.y==0 && !moves.containsKey(t) && moves.size()<1024,"Invalid move");
            moves.put(t,ORIGIN.add(p));
        }
        check(kind.equals("combat") || (wall.isEmpty() && moves.isEmpty()),"Interventions require combat");
        calibration=flag(args,"fixture",false)?new Calibration(args):null;
    }

    static JsonObject command(Lab lab,JsonObject args) throws Exception {
        var op=str(args,"action");
        var job=lab.take;
        if(op.equals("arm")){
            check(job==null,"A take is already active");
            job=new TakeProbe(lab,args);
            lab.take=job;
            try {
                if(job.kind.equals("material"))lab.bridge.view.lens.fixedSky(true);
                if(job.calibration!=null && job.kind.equals("combat")){
                    lab.observer.getAttribute(Attributes.KNOCKBACK_RESISTANCE).addTransientModifier(
                            new AttributeModifier(ANCHOR,1,AttributeModifier.Operation.ADD_VALUE));
                    job.anchored=true;
                }
                job.apply(0);
                job.sample(0);
            } catch(RuntimeException e){job.close();throw e;}
        } else {
            check(job!=null && job.cast.equals(str(args,"cast")),"Unknown or different take");
            switch(op){
                case "stop" -> job.close();
                case "status" -> {}
                case "toggle" -> {
                    check(job.calibration!=null && job.kind.equals("performance"),"Only calibration performance runs support toggle");
                    job.enabled=flag(args,"enabled",true);
                    job.calibration.beam(0,"active",job.subject.position().add(0,1,0),job.subject.position().add(0,1,18));
                }
                default -> throw new IllegalArgumentException("Expected arm, toggle, status or stop");
            }
        }
        return obj("cast",job.cast,"startGameTime",job.start,"actor",job.subject.getStringUUID(),
                "samples",job.samples,"error",job.failed,"fixture",job.calibration!=null,
                "draws",lab.bridge.view.lens.draws,"enabled",job.enabled);
    }

    void close(){
        if(kind.equals("material"))lab.bridge.view.lens.fixedSky(false);
        if(anchored){
            lab.observer.getAttribute(Attributes.KNOCKBACK_RESISTANCE).removeModifier(ANCHOR);
            anchored=false;
        }
        lab.take=null;
        lab.bridge.view.lens.receive(null);
    }
    void update(boolean before){
        if(failed!=null) return;
        try{
            check(scope.equals(lab.trace.scope) && lab.trace.active() && subject.level()==lab.level &&
                    !subject.isRemoved(),"Lost take subject, dimension or trace");
            if(kind.equals("performance"))return;
            long tick=lab.level.getGameTime()-start+(before?1:0);
            if(tick>last)return;
            check(tick==samples,"Non-consecutive simulation ticks");
            if(before)apply((int)tick);else sample((int)tick);
        }catch(RuntimeException ex){
            failed=ex.toString();
            lab.bridge.view.lens.receive(null);
            throw ex;
        }
    }
    private void apply(int tick){
        if(tick==wallAt){
            if(range!=null)range.insert();
            else{
                for(var p:wall)check(lab.level.isEmptyBlock(p),"Wall site changed before placement");
                for(var p:wall)lab.level.setBlockAndUpdate(p,Blocks.STONE.defaultBlockState());
            }
            var cells=new JsonArray();
            for(var p:wall){
                check(lab.level.getBlockState(p).is(Blocks.STONE),"Wall readback failed at "+p);
                cells.add(GSON.toJsonTree(CheckedTemplate.point(p)));
            }
            var event=obj("cast",cast,"skillTick",tick,"block","minecraft:stone",
                    "worldCells",cells,"readGameTime",lab.level.getGameTime(),"phase",tick==0?"setup":"pre");
            if(range!=null)event.addProperty("sha256",range.sha256);
            lab.trace.record("take.wall",subject,event);
        }
        if(moves.containsKey(tick)){
            var pos=moves.get(tick);
            lab.move(lab.observer,pos,obj("yaw",180,"pitch",0));
            lab.trace.record("take.move",subject,obj("cast",cast,"skillTick",tick,"requestedFeet",vec(pos)));
        }
    }
    private void sample(int tick){
        var p=lab.observer;
        var box=p.getBoundingBox();
        var row=obj("cast",cast,"skillTick",tick,"fixture",calibration!=null,"subjectFeet",vec(subject.position()),
                "subjectAge",subject.tickCount,"observer",p.getStringUUID(),"feet",vec(p.position()),"eye",vec(p.getEyePosition()),
                "box",new double[]{box.minX,box.minY,box.minZ,box.maxX,box.maxY,box.maxZ},
                "mode",p.gameMode.getGameModeForPlayer().getName(),"armor",p.getArmorValue(),"blocking",p.isBlocking(),
                "knockbackResistance",p.getAttributeValue(Attributes.KNOCKBACK_RESISTANCE),"anchored",anchored,
                "invulnerable",p.getAbilities().invulnerable,"invulnerableTicks",p.invulnerableTime,
                "effects",p.getActiveEffects().stream().map(Object::toString).toList(),
                "hp",p.getHealth(),"absorption",p.getAbsorptionAmount());
        if(range!=null)range.sample(row);
        if(wallAt>=0 && tick>=wallAt)row.addProperty("wallConfirmed",wall.stream().allMatch(at->lab.level.getBlockState(at).is(Blocks.STONE)));
        if(calibration!=null)calibration.tick(tick,row);
        lab.trace.record("take.sample",subject,row);
        samples++;
    }

    /** Instrument calibration, never enabled for host casts. Uses native block clipping and LivingEntity.hurt. */
    private final class Calibration {
        final int warning,fire,reset,stop,fade;
        final Sheep sheep;
        boolean attempted;
        Calibration(JsonObject a){
            check(subject instanceof Sheep && ((Sheep)subject).isNoAi(),"Only a stationary vanilla sheep can calibrate a take");
            sheep=(Sheep)subject;
            warning=integer(a,"warning",0,last,74);
            fire=integer(a,"fire",1,last,96);
            reset=integer(a,"reset",1,last,109);
            stop=integer(a,"stop",1,last,119);
            fade=integer(a,"fade",1,last,127);
            check(!kind.equals("combat") || warning<fire && fire<reset && reset<stop && stop<=fade && fade<=last,
                    "Invalid calibration intervals");
            if(kind.equals("material"))sheep.setColor(opt(a,"variant","A").equals("B")?DyeColor.BLUE:DyeColor.RED);
        }
        void beam(int t,String phase,Vec3 src,Vec3 end){
            lab.bridge.view.lens.receive(!enabled || phase.equals("off")?null:
                new TakeLens.Beam(cast,scope,subject.getId(),t,src,end,phase,kind.equals("performance")));
        }
        void tick(int t,JsonObject row){
            if(kind.equals("material")){
                float angle= (float)(35*Math.sin(t*0.12));
                sheep.setYRot(angle);sheep.setYBodyRot(angle);sheep.setYHeadRot(angle);
                row.addProperty("yaw",angle);
                return;
            }
            var from=range!=null?range.from:sheep.position().add(0,1,0);
            var far=range!=null?range.to:from.add(0,0,20);
            if(kind.equals("performance")){beam(t,"active",from,far);return;}
            var hit=lab.level.clip(new ClipContext(from,far,ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,sheep));
            var end=hit.getLocation();
            boolean blocked=hit.getType()==HitResult.Type.BLOCK;
            String phase=t<warning?"off":t<fire?"warning":t<stop?"active":t<fade?"fade":"off";
            var p=lab.observer;
            var expanded=p.getBoundingBox().inflate(.84);
            boolean contact=expanded.clip(from,end).isPresent();
            if(t==reset)attempted=false;
            boolean eligible=!attempted && phase.equals("active");
            boolean attempt=eligible && contact;
            var ray=obj("cast",cast,"skillTick",t,"phase",phase,"origin",vec(from),"endpoint",vec(end),
                    "blocked",blocked,"block",blocked?CheckedTemplate.point(hit.getBlockPos()):null,
                    "contact",contact,"eligible",eligible,"attempt",attempt,"targetUuid",p.getStringUUID());
            if(range!=null)ray.addProperty("clear",!blocked || from.distanceTo(end)+1e-6>=from.distanceTo(range.aim));
            if(attempt){
                check(p.gameMode.getGameModeForPlayer()==GameType.SURVIVAL && p.getHealth()>2,"Unsafe calibration target");
                attempted=true;
                float hp=p.getHealth();
                long seq=lab.trace.sequence();
                boolean accepted=p.hurt(lab.level.damageSources().mobAttack(sheep),2);
                ray.addProperty("afterSeq",seq);
                ray.addProperty("throughSeq",lab.trace.sequence());
                ray.addProperty("hpBefore",hp);ray.addProperty("hpAfter",p.getHealth());
                ray.addProperty("accepted",accepted);
            }
            lab.trace.record("take.ray",sheep,ray);
            beam(t,phase,from,end);
        }
    }
}
