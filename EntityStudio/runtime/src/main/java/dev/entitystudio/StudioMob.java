package dev.entitystudio;

import java.util.*;
import net.minecraft.core.particles.ParticleTypes;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.network.syncher.*;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.server.level.ServerBossEvent;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.sounds.*;
import net.minecraft.world.Difficulty;
import net.minecraft.world.BossEvent;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.*;
import net.minecraft.world.entity.ai.goal.*;
import net.minecraft.world.entity.ai.goal.target.*;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.*;
import net.minecraft.world.phys.*;
import net.neoforged.neoforge.common.NeoForge;

/** The gameplay clock is authoritative. Tuning is captured at cast, aim at the lock cue. */
public final class StudioMob extends PathfinderMob {
    private static final EntityDataAccessor<String> MOVE=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.STRING);
    private static final EntityDataAccessor<Integer> FRAME=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.INT);
    private static final EntityDataAccessor<Integer> STAGE=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.INT);
    private static final EntityDataAccessor<Integer> HIT=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.INT);
    private static final EntityDataAccessor<Integer> END=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.INT);
    private static final EntityDataAccessor<Float> RADIUS=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.FLOAT);
    private static final EntityDataAccessor<Float> HEADING=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.FLOAT);
    private static final EntityDataAccessor<Float> DX=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.FLOAT);
    private static final EntityDataAccessor<Float> DY=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.FLOAT);
    private static final EntityDataAccessor<Float> DZ=SynchedEntityData.defineId(StudioMob.class,EntityDataSerializers.FLOAT);
    public final Definition def;
    int cooldown;
    boolean manual;
    int casts;
    private int castStage=1;
    /** Stage selected when the active action began. A mid-cast enrage affects the next action. */
    public int castStage(){return castStage;}
    private double centerX,centerY,centerZ;
    private float castDamage;
    private int castCooldown;
    private UUID locked;
    private final Set<UUID> struck=new LinkedHashSet<>();
    private record Contact(String clip,Vec3 feet,Vec3 aim,float heading,float radius) {}
    private Contact predicted;
    private Optional<RigPose.Region> predictedRegion=Optional.empty();
    private ServerBossEvent bar;
    int renderedFrame=-2;
    float renderedPose=-1;
    boolean drawnWarning;
    /** Client render telemetry. The server never consumes or trusts these fields. */
    public void noteDraw(float time,boolean decal) {
        renderedFrame=frame();
        renderedPose=time;
        drawnWarning=decal;
    }
    record Tuning(int hit,int recovery,int cooldown,float damage,float radius) {}
    Tuning tuning;

    StudioMob(EntityType<? extends PathfinderMob> type,Level level,Definition def) {
        super(type,level);
        this.def=def;
        var a=def.attack();
        tuning=new Tuning(a.hit(),def.duration()-a.hit(),a.cooldown(),a.damage(),a.radius());
        xpReward=def.body().xp();
        if (level.isClientSide) return;
        if (def.boss()!=null) {
            bar=new ServerBossEvent(getDisplayName(),BossEvent.BossBarColor.BLUE,BossEvent.BossBarOverlay.NOTCHED_10);
            bar.setVisible(false);
            if (def.boss().activation().equals("always")) enableBoss();
        }
        goalSelector.addGoal(0,new FloatGoal(this));
        if (!def.behavior().temper().equals("passive")) {
            targetSelector.addGoal(1,new HurtByTargetGoal(this));
            if (def.behavior().temper().equals("hostile"))
                targetSelector.addGoal(2,new NearestAttackableTargetGoal<>(this,Player.class,true));
            goalSelector.addGoal(1,new Approach());
        }
        if (def.behavior().wander()) goalSelector.addGoal(5,new WaterAvoidingRandomStrollGoal(this,.76,55));
        if (def.behavior().look()) goalSelector.addGoal(7,new LookAtPlayerGoal(this,Player.class,7));
    }
    private final class Approach extends Goal {
        Approach() {setFlags(EnumSet.of(Flag.MOVE,Flag.LOOK));}
        @Override public boolean canUse() {return getTarget()!=null && getTarget().isAlive() && !manual;}
        @Override public boolean requiresUpdateEveryTick() {return true;}
        @Override public void tick() {
            var t=getTarget();
            if (t==null) return;
            if (frame()>=0) {getNavigation().stop();return;}
            getLookControl().setLookAt(t,35,25);
            if (distanceTo(t)>def.attack().reach()+.12 || !hasLineOfSight(t)) {
                if (getNavigation().isDone() || tickCount%8==0) getNavigation().moveTo(t,1.14);
            } else getNavigation().stop();
        }
        @Override public void stop() {getNavigation().stop();}
    }

    @Override protected void defineSynchedData(SynchedEntityData.Builder b) {
        super.defineSynchedData(b);
        b.define(MOVE,"");
        b.define(STAGE,0);
        b.define(FRAME,-1); b.define(HIT,1); b.define(END,2);
        b.define(RADIUS,0f); b.define(HEADING,0f); b.define(DX,0f); b.define(DY,0f); b.define(DZ,0f);
    }
    public int frame(){return entityData.get(FRAME);}
    public int stage(){return entityData.get(STAGE);}
    public void enableBoss() {
        if (bar==null || stage()!=0) return;
        setPersistenceRequired();
        entityData.set(STAGE,1);
        bar.setName(getDisplayName());
        bar.setProgress(getHealth()/getMaxHealth());
        bar.setVisible(true);
    }
    private void enrage(boolean effects) {
        if (bar==null || stage()!=1) return;
        var r=def.boss().rage();
        tuning=new Tuning(r.hit(),r.recovery(),r.cooldown(),r.damage(),r.radius());
        entityData.set(STAGE,2);
        bar.setColor(BossEvent.BossBarColor.RED);
        if (effects) {
            StudioDebug.emit(this,"boss.stage","stage",2,"next",tuning);
            ((ServerLevel)level()).sendParticles(ParticleTypes.ELECTRIC_SPARK,getX(),getEyeY(),getZ(),34,.9,.7,.9,.15);
            playSound(SoundEvents.AMETHYST_BLOCK_RESONATE,1.0f,.65f);
        }
    }
    @Override public void startSeenByPlayer(ServerPlayer p) {
        super.startSeenByPlayer(p);
        if (bar!=null) bar.addPlayer(p);
    }
    @Override public void stopSeenByPlayer(ServerPlayer p) {
        super.stopSeenByPlayer(p);
        if (bar!=null) bar.removePlayer(p);
    }
    public int hit(){return entityData.get(HIT);}
    public int end(){return entityData.get(END);}
    public float radius(){return entityData.get(RADIUS);}
    public float heading(){return entityData.get(HEADING);}
    public Vec3 center(){
        return level().isClientSide?position().add(decalOffset())
                                   :new Vec3(centerX,centerY,centerZ);
    }
    public Vec3 decalOffset(){return new Vec3(entityData.get(DX),entityData.get(DY),entityData.get(DZ));}
    public String phase() {
        int t=frame();
        if (!isAlive()) return "dead";
        if (t<0) return "idle";
        if (hit()==0) return "playback";
        return t<hit()?"windup":t==hit()?"impact":"recover";
    }
    public String animationClip() {
        return frame()<0?"idle":entityData.get(MOVE);
    }
    private int sourceHit(){return def.combat(animationClip(),"damage").tick();}
    private int sourceLength(){return def.clips().get(animationClip()).length();}
    private int at(int authored) {
        if (hit()==0) return authored;
        int base=sourceHit();
        return (int)Math.round(authored<=base?(double)authored*hit()/base:
                hit()+(double)(authored-base)*(end()-hit())/(sourceLength()-base));
    }
    public int warningFrom() {
        return frame()<0 || hit()==0 ? -1:at(def.combat(animationClip(),"warning").tick());
    }
    public float animationTime(float partial) {
        if(frame()<0) return tickCount+partial;
        if(hit()==0) return Math.min(frame()+partial,end());
        int base=sourceHit();
        float t=Math.min(frame()+partial,end());
        return t<=hit()?t*base/hit():base+(sourceLength()-base)*(t-hit())/(end()-hit());
    }
    /** Sample a named animation without changing the entity or advancing the simulation. */
    public RigPose poseAt(String clip,double tick) {
        return new RigPose(def,clip,tick,position(),frame()>=0?heading():yBodyRot,frame()>=0?center():null,
                           0,0,frame()>=0?radius():def.attack().radius());
    }
    public RigPose pose(float fraction) {
        float partial=level().tickRateManager().isFrozen()?0:Math.clamp(fraction,0,1);
        Vec3 feet=level().isClientSide?getPosition(partial):position();
        if (frame()>=0)
            return new RigPose(def,animationClip(),animationTime(partial),feet,heading(),
                    level().isClientSide?feet.add(decalOffset()):center(),0,0,radius());
        float yaw=level().isClientSide?net.minecraft.util.Mth.rotLerp(partial,yBodyRotO,yBodyRot):yBodyRot;
        return new RigPose(def,"idle",tickCount+partial,feet,yaw,null,walkAnimation.position(partial)*2.2,
                Math.clamp(walkAnimation.speed(partial)*2.5,0,1),def.attack().radius());
    }
    public RigPose.Anchor socket(String name,float fraction){return pose(fraction).socket(name);}
    public Optional<RigPose.Region> impactRegion() {
        if(frame()<0 || hit()==0) return Optional.empty();
        var damage=def.combat(animationClip(),"damage");
        if (damage.volume()==null) return Optional.empty();
        var now=new Contact(animationClip(),position(),center(),heading(),radius());
        if (!now.equals(predicted)) {
            predictedRegion=poseAt(animationClip(),damage.tick()).region(damage.volume());
            predicted=now;
        }
        return predictedRegion;
    }
    /** Play a non-combat animation once, in place. No target, damage, or attack cooldown. */
    public boolean playOnce(String clip) {
        if (level().isClientSide || !isAlive() || frame()>=0 || !def.clips().containsKey(clip)
                || def.combat(clip,"damage")!=null) return false;
        locked=null;
        struck.clear();
        casts++;
        castStage=1;
        entityData.set(MOVE,clip);
        entityData.set(HIT,0);
        entityData.set(END,def.clips().get(clip).length());
        entityData.set(RADIUS,0f);
        entityData.set(HEADING,yBodyRot);
        var forward=Vec3.directionFromRotation(0,yBodyRot).scale(def.attack().reach());
        centerX=getX()+forward.x;centerY=getY();centerZ=getZ()+forward.z;
        entityData.set(FRAME,0);
        hold();
        StudioDebug.emit(this,"animation.start","clip",clip,"cast",casts,"end",end());
        dispatch((ServerLevel)level());
        return true;
    }
    private void aim(Vec3 v) {
        var length=v.horizontalDistance();
        if (length<.001) return;
        var at=v.scale(Math.min(length,def.attack().reach())/length);
        centerX=getX()+at.x;centerY=getY();centerZ=getZ()+at.z;
        entityData.set(HEADING,(float)Math.toDegrees(Math.atan2(-v.x,v.z)));
    }
    boolean cast(LivingEntity target,boolean skipCooldown) {
        return tryCast(def.attack().clip(),target,skipCooldown);
    }
    public boolean tryCast(String clip,LivingEntity target,boolean skipCooldown) {
        return beginCast(clip,target,skipCooldown,false);
    }
    /** Replace a running action only after the new request has been validated. */
    public boolean switchCast(String clip,LivingEntity target) {
        return beginCast(clip,target,true,true);
    }
    private boolean beginCast(String clip,LivingEntity target,boolean skipCooldown,boolean replace) {
        if (level().isClientSide || !isAlive() || (!replace && frame()>=0) || (!skipCooldown && cooldown>0)) return false;
        var contact=def.combat(clip,"damage");
        if (contact==null) return false;
        if (!target.isAlive() || target.level()!=level() || target==this || target.isSpectator()) return false;
        var v=target.position().subtract(position()).multiply(1,0,1);
        var length=v.horizontalDistance();
        if (length<.001 || length>def.attack().reach()+.25) return false;
        if (replace && frame()>=0) {
            interrupt("switch");
            if (frame()>=0 || !isAlive()) return false;
        }
        aim(v);
        locked=target.getUUID();
        struck.clear();
        castDamage=tuning.damage;
        castCooldown=tuning.cooldown;
        casts++;
        boolean main=clip.equals(def.attack().clip());
        castStage=main && stage()==2 ? 2 : 1;
        entityData.set(MOVE,clip);
        entityData.set(HIT,main?tuning.hit:contact.tick());
        entityData.set(END,main?tuning.hit+tuning.recovery:def.clips().get(clip).length());
        entityData.set(RADIUS,tuning.radius);
        entityData.set(FRAME,0);
        hold();
        dispatch((ServerLevel)level());
        return true;
    }
    private void dispatch(ServerLevel world) {
        int started=casts;
        for (var cue:def.cues(animationClip())) {
            if (frame()<0 || casts!=started) return;
            if (at(cue.tick())!=frame()) continue;
            if (cue.track().equals("combat")) switch(cue.action()) {
                case "start" -> {
                    StudioDebug.emit(this,"skill.start","skill",animationClip(),"cast",casts,"target",locked.toString(),
                            "hit",hit(),"end",end(),"damage",castDamage,"yaw",heading());
                    playSound(SoundEvents.AMETHYST_BLOCK_HIT,1.1f,.66f);
                }
                case "lock" -> {
                    if (world.getEntity(locked) instanceof LivingEntity target && target.isAlive())
                        aim(target.position().subtract(position()).multiply(1,0,1));
                    hold();
                    StudioDebug.emit(this,"skill.lock","cast",casts,"yaw",heading(),"target",locked.toString());
                }
                case "warning" -> StudioDebug.emit(this,"warning","cast",casts,
                        "center",new double[]{centerX,centerY,centerZ},"radius",radius(),"volume",cue.volume());
                case "damage" -> impact(world);
                case "knockback" -> {
                    int pushed=0;
                    for (UUID id:struck) if (world.getEntity(id) instanceof LivingEntity e && e.isAlive()) {
                        e.knockback(def.attack().knockback(),getX()-e.getX(),getZ()-e.getZ());
                        pushed++;
                    }
                    struck.clear();
                    StudioDebug.emit(this,"skill.knockback","cast",casts,"count",pushed);
                }
                case "end" -> {
                    cooldown=castCooldown;
                    StudioDebug.emit(this,"skill.end","cast",casts,"cooldown",cooldown);
                }
            }
            if (frame()<0 || casts!=started) return;
            var anchor=poseAt(animationClip(),animationTime(0)).socket(cue.socket()==null?"$root":cue.socket());
            StudioDebug.timeline(this,cue,anchor);
            NeoForge.EVENT_BUS.post(new StudioCueEvent(this,cue,anchor));
        }
        if (casts==started && frame()>=end()) {
            if (hit()==0) StudioDebug.emit(this,"animation.end","clip",animationClip(),"cast",casts);
            entityData.set(FRAME,-1);
            locked=null;
            struck.clear();
        }
    }
    private void hold() {
        getNavigation().stop();
        setXxa(0);setZza(0);
        setDeltaMovement(0,getDeltaMovement().y,0);
        setYRot(heading());setYHeadRot(heading());setYBodyRot(heading());
        syncOffset();
    }
    private void syncOffset() {
        entityData.set(DX,(float)(centerX-getX()));
        entityData.set(DY,(float)(centerY-getY()));
        entityData.set(DZ,(float)(centerZ-getZ()));
    }
    @Override public void tick() {
        super.tick();
        if (level().isClientSide) return;
        if (stage()>0 && bar!=null) {
            if (!isAlive()) {bar.setVisible(false);return;}
            bar.setProgress(getHealth()/getMaxHealth());
            if (stage()==1 && getHealth()<=getMaxHealth()*def.boss().threshold()) enrage(true);
        }
        if (!isAlive()) return;
        if (cooldown>0) cooldown--;
        if (frame()>=0) {
            int next=frame()+1;
            hold();
            entityData.set(FRAME,next);
            dispatch((ServerLevel)level());
        } else if (!isNoAi() && !manual && cooldown==0 && getTarget()!=null && hasLineOfSight(getTarget())
                  && Math.abs(getY()-getTarget().getY())<=def.attack().vertical()
                  && level().getDifficulty()!=Difficulty.PEACEFUL) {
            cast(getTarget(),false);
        }
    }

    private void impact(ServerLevel level) {
        var center=center();
        double r=radius(),height=def.attack().vertical();
        var region=impactRegion();
        var area=region.map(RigPose.Region::bounds).orElse(new AABB(center,center).inflate(r,height,r));
        int hitCount=0;
        StudioDebug.emit(this,"impact","cast",casts,"center",new double[]{center.x,center.y,center.z},"radius",radius());
        for(var e:level.getEntitiesOfClass(LivingEntity.class,area.inflate(2),
                e->e!=this && e.isAlive() && !e.isSpectator() && !isAlliedTo(e) &&
                            (e instanceof Player || e.getUUID().equals(locked)))) {
            Vec3 delta=e.position().subtract(center);
            String result;
            if (region.isPresent()?!region.get().contains(e.getBoundingBox().getCenter()):
                    delta.horizontalDistanceSqr()>r*r+1e-7) result="outside";
            else if (region.isEmpty() && Math.abs(delta.y)>height) result="height";
            else if (def.attack().lineOfSight() && level.clip(new ClipContext(getEyePosition(),
                    e.getBoundingBox().getCenter(),ClipContext.Block.COLLIDER,ClipContext.Fluid.NONE,this))
                    .getType()==HitResult.Type.BLOCK) result="cover";
            else {
                boolean applied=e.hurt(damageSources().mobAttack(this),castDamage);
                result=applied?"hit":"rejected";
                if (applied) {
                    hitCount++;
                    struck.add(e.getUUID());
                }
            }
            StudioDebug.emit(this,"hit.check","cast",casts,"victim",e.getStringUUID(),"result",result,
                    "distance",delta.horizontalDistance(),"dy",delta.y);
        }
        StudioDebug.emit(this,"settled","cast",casts,"hits",hitCount);
        level.sendParticles(ParticleTypes.CRIT,centerX,centerY+.19,centerZ,27,.7,.13,.7,.21);
        level.sendParticles(ParticleTypes.ELECTRIC_SPARK,centerX,centerY+.28,centerZ,22,.9,.15,.9,.16);
        StudioDebug.emit(this,"particles","crit",27,"electricSpark",22,"cast",casts);
        playSound(SoundEvents.TRIDENT_HIT_GROUND,1.05f,.68f);
        playSound(SoundEvents.AMETHYST_BLOCK_BREAK,1.3f,.72f);
    }

    public boolean cancelCast() {return interrupt("cancel");}
    boolean interrupt(String reason) {
        if (frame()<0 || level().isClientSide) return false;
        var event=new StudioInterruptEvent(this,reason);
        // The section manager may stop tracking before serializing this entity. Release
        // client instances on unload but retain the server clock, target and hit history.
        boolean unloading="unload".equals(reason);
        String topic=(hit()==0?"animation.":"skill.")+(unloading?"unload":"cancel");
        StudioDebug.emit(this,topic,"cast",casts,"reason",reason,
                "frame",frame(),"clip",event.clip(),"stage",castStage,"poseTick",event.poseTick());
        if (!unloading) {
            entityData.set(FRAME,-1);
            struck.clear();
            locked=null;
            predicted=null;
        }
        NeoForge.EVENT_BUS.post(event);
        return true;
    }
    @Override public void die(DamageSource cause) {
        interrupt("death");
        super.die(cause);
    }
    @Override public void addAdditionalSaveData(CompoundTag tag) {
        super.addAdditionalSaveData(tag);
        tag.putInt("StudioCooldown",cooldown);
        tag.putInt("StudioCasts",casts);
        tag.putInt("StudioStage",stage());
        if (frame()<0) return;
        var p=new CompoundTag();
        // Vanilla copies NBT into the destination before the original mob emits its leave event.
        // Keep a cast local to its dimension, even when the new position is near the old aim point.
        p.putString("Dimension",level().dimension().location().toString());
        p.putString("Move",animationClip());
        p.putInt("CastStage",castStage);
        var victims=new net.minecraft.nbt.ListTag();
        for (var id:struck) victims.add(net.minecraft.nbt.NbtUtils.createUUID(id));
        p.put("Struck",victims);
        p.putInt("Frame",frame());p.putInt("Hit",hit());p.putInt("End",end());
        p.putFloat("Damage",castDamage);p.putFloat("Radius",radius());p.putFloat("Yaw",heading());
        p.putInt("Cooldown",castCooldown);
        p.putDouble("X",centerX);p.putDouble("Y",centerY);p.putDouble("Z",centerZ);
        if (locked!=null) p.putUUID("Target",locked);
        tag.put("StudioAction",p);
    }
    @Override public void readAdditionalSaveData(CompoundTag tag) {
        super.readAdditionalSaveData(tag);
        cooldown=Math.clamp(tag.getInt("StudioCooldown"),0,1200);
        casts=Math.max(0,tag.getInt("StudioCasts"));
        if (tag.getInt("StudioStage")>0) {
            enableBoss();
            if (tag.getInt("StudioStage")==2) enrage(false);
        }
        var p=tag.getCompound("StudioAction");
        if (p.contains("Dimension") && !p.getString("Dimension").equals(level().dimension().location().toString())) return;
        String move=p.contains("Move")?p.getString("Move"):def.attack().clip();
        if (!def.clips().containsKey(move)) return;
        boolean playback=def.combat(move,"damage")==null;
        if (playback && (p.getInt("Hit")!=0 || p.getInt("End")!=def.clips().get(move).length())) return;
        if (!playback && (!p.hasUUID("Target") || p.getInt("Hit")<1)) return;
        if (p.getInt("End")<=p.getInt("Hit") ||
                p.getInt("Frame")<0 || p.getInt("Frame")>=p.getInt("End") || p.getInt("End")>1400) return;
        centerX=p.getDouble("X");centerY=p.getDouble("Y");centerZ=p.getDouble("Z");
        if (!(position().distanceToSqr(centerX,centerY,centerZ)<=32*32)) return;
        locked=playback?null:p.getUUID("Target");
        struck.clear();
        for(var tagId:p.getList("Struck",net.minecraft.nbt.Tag.TAG_INT_ARRAY)) {
            if (tagId instanceof net.minecraft.nbt.IntArrayTag id && id.size()==4)
                struck.add(net.minecraft.nbt.NbtUtils.loadUUID(id));
        }
        entityData.set(MOVE,move);
        castStage=p.getInt("CastStage")==2?2:1;
        castDamage=Math.clamp(p.getFloat("Damage"),0,2048);
        castCooldown=Math.clamp(p.getInt("Cooldown"),0,1200);
        entityData.set(FRAME,p.getInt("Frame"));
        entityData.set(HIT,p.getInt("Hit"));entityData.set(END,p.getInt("End"));
        entityData.set(HEADING,p.getFloat("Yaw"));
        entityData.set(RADIUS,playback?0f:Math.clamp(p.getFloat("Radius"),.1f,12f));
        syncOffset();
    }
}
