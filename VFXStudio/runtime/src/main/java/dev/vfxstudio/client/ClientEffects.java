package dev.vfxstudio.client;

import dev.entitystudio.*;
import dev.vfxstudio.*;
import java.util.*;
import java.util.function.Consumer;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.renderer.RenderType;
import net.minecraft.world.phys.AABB;
import net.neoforged.neoforge.client.event.*;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.entity.EntityLeaveLevelEvent;
import studio.embed.VfxClip;

/** Created on the physical client only. One lifetime per action and cue, never per render pass. */
public final class ClientEffects {
    private static final int MAX_ACTIVE=96, MAX_VERTICES=155000, RANGE=96;
    private static final Map<String,Live> active=new LinkedHashMap<>();
    private static final Set<String> seen=new LinkedHashSet<>();
    private static final Map<UUID,Integer> current=new LinkedHashMap<>();
    private static final Set<String> interrupted=new LinkedHashSet<>();
    private static final Map<String,Integer> progress=new LinkedHashMap<>();
    private static long frame;
    private static ClientLevel scene;
    private static String session="";
    // Keep all Photon types in the optional adapter so a pure legacy installation can load this class.
    interface Playback {
        void move(RigPose.Anchor pose,int age,boolean frozen);
        int particles();
        boolean invalidated();
        void stop();
    }
    private static final boolean PHOTON = net.neoforged.fml.ModList.get().isLoaded("photon")
            && !Boolean.getBoolean("vfxstudio.legacy");
    private static final class Live {
        final Signal p;
        final VfxClip clip;
        final ReefPack.Binding binding;
        final int delay;
        RigPose.Anchor anchor;
        double age;
        boolean drawn;
        Playback player;
        int firstVisibleAge=-1;
        boolean tried, populated;
        void dispose(){
            if(player!=null){player.stop();player=null;}
        }
        boolean nativeEffect(){
            if(!PHOTON)return false;
            if(!tried){
                tried=true;
                firstVisibleAge=(int)age;
                player=PhotonPlayback.start(p.effect(),scene,anchor);
                if(player==null)note("fallback","missing_or_invalid_fx",0);
                else note("emitted","photon",0);
            }
            if(player==null)return false;
            if(player.invalidated()){
                dispose();note("fallback","photon_reload",0);return false;
            }
            player.move(anchor,(int)age,scene.tickRateManager().isFrozen());
            if(!populated&&player.particles()>0){
                populated=true;
                note("populated","photon",player.particles());
            }
            return true;
        }
        String culled="";
        Live(Signal packet){
            p=packet;clip=VfxStudio.PACK.get(p.effect());anchor=p.anchor();
            binding=p.source().equals("preview")?null:VfxStudio.PACK.select(p.clip(),p.cueId(),p.stage());
            delay=binding==null?0:binding.offsetTicks();age=-delay;
        }
        StudioMob mob(){
            if(scene!=null&&scene.getEntity(p.networkId()) instanceof StudioMob entity&&entity.getUUID().equals(p.entityUUID()))return entity;
            return null;
        }
        double time(StudioMob mob){
            long ageTicks=clock()-p.gameTime();
            int known=progress.getOrDefault(p.castKey(),p.tick())-p.tick();
            double t=Math.max(known,ageTicks);
            if(mob!=null&&mob.animationClip().equals(p.clip())&&mob.frame()>=0)t=Math.max(t,mob.frame()-p.tick());
            return Math.max(age,t-delay);
        }
        void note(String event,String reason,int vertices){
            var mob=mob();
            Observation.record(mob!=null?mob:Minecraft.getInstance().player,p,event,reason,clock(),frame,active.size(),observer(),
                               Signal.xyz(anchor.position()),Signal.axes(anchor),age,vertices);
        }
        void cull(String reason){
            if(!culled.equals(reason)){culled=reason;note("culled",reason,0);}
        }
    }
    public static Consumer<Signal> install(){
        NeoForge.EVENT_BUS.addListener(ClientEffects::render);
        NeoForge.EVENT_BUS.addListener(ClientEffects::leave);
        NeoForge.EVENT_BUS.addListener(ClientEffects::logout);
        NeoForge.EVENT_BUS.addListener(ClientEffects::tick);
        Observation.stopPreview=id->Minecraft.getInstance().execute(()->stop(v->v.p.source().equals("preview")&&v.p.instanceId().equals(id),"preview_stop"));
        return ClientEffects::receive;
    }
    private static long clock(){
        return scene==null?0:VfxStudio.observedGameTime(scene.getGameTime());
    }
    private static String observer(){
        var player=Minecraft.getInstance().player;
        return player==null?"":player.getStringUUID();
    }
    private static void stats(){Observation.stats(frame,observer(),active.size());}
    private static void stop(java.util.function.Predicate<Live> match,String why){
        for(var it=active.values().iterator();it.hasNext();){
            Live v=it.next();
            if(match.test(v)){it.remove();v.dispose();v.note("stopped",why,0);}
        }
        stats();
    }
    private static void clear(String why){
        stop(v->true,why);seen.clear();current.clear();interrupted.clear();progress.clear();session="";
    }
    private static void ensureScene(){
        var level=Minecraft.getInstance().level;
        if(scene!=level){clear("world_change");scene=level;}
    }
    private static void logout(ClientPlayerNetworkEvent.LoggingOut e){clear("logout");scene=null;}
    private static void leave(EntityLeaveLevelEvent e){
        if(e.getLevel()!=scene||!(e.getEntity() instanceof StudioMob mob))return;
        stop(v->v.p.entityUUID().equals(mob.getUUID()),mob.isAlive()?"unload":"death");
    }
    private static void receive(Signal p){
        ensureScene();
        if(scene==null)return;
        if(!session.isEmpty()&&!session.equals(p.session()))clear("new_session");
        session=p.session();
        boolean demo=p.source().equals("preview");
        if(!p.dimension().equals(scene.dimension().location().toString())){
            Observation.record(Minecraft.getInstance().player,p,"culled","world_mismatch",clock(),frame,active.size(),observer(),p.position(),p.axes(),0,0);
            return;
        }
        if(!p.reason().isEmpty()){
            interrupted.add(p.castKey());
            if(interrupted.size()>2048)interrupted.remove(interrupted.iterator().next());
            stop(v->v.p.castKey().equals(p.castKey()),p.reason());
            return;
        }
        Live v=new Live(p);v.age=v.time(null);
        v.note("received","",0);
        if(!p.revision().equals(VfxStudio.PACK.revision())||v.clip==null||(!demo&&v.binding==null)){
            v.cull("resource_mismatch");return;
        }
        if(!seen.add(p.instanceId())){v.note("duplicate","already_received",0);return;}
        if(seen.size()>8192)seen.remove(seen.iterator().next());
        if(interrupted.contains(p.castKey())){v.cull("interrupted");return;}
        if(!demo){
            int last=current.getOrDefault(p.entityUUID(),-1);
            if(last>p.cast()){v.cull("stale_cast");return;}
            if(last<p.cast()){
                stop(a->a.p.source().equals("combat")&&a.p.entityUUID().equals(p.entityUUID())&&a.p.cast()!=p.cast(),"switch");
                current.put(p.entityUUID(),p.cast());
                if(current.size()>2048)current.remove(current.keySet().iterator().next());
            }
            progress.merge(p.castKey(),p.tick(),Math::max);
            if(progress.size()>2048)progress.remove(progress.keySet().iterator().next());
            boolean impact=p.signal().equals("reef/impact"),end=p.signal().equals("reef/clear");
            if(impact||end)stop(a->a.p.castKey().equals(p.castKey())&&a.binding!=null&&
                (a.binding.stop().equals("impact")||end&&(a.binding.stop().equals("clear")||a.binding.mode().equals("follow"))),
                end?"clear":"impact");
            if(v.binding.stop().equals("impact")&&progress.get(p.castKey())>=p.hit()){v.cull("past_impact");return;}
        }
        if(v.age>=v.clip.duration){v.cull("expired");return;}
        if(active.size()>=MAX_ACTIVE){v.cull("instance_budget");return;}
        active.put(p.instanceId(),v);v.note("created","",0);stats();
    }
    private static void tick(ClientTickEvent.Post e){
        ensureScene();
        if(scene!=null)update(0);
    }
    private static void update(float partial){
        for(var it=active.values().iterator();it.hasNext();){
            Live v=it.next();
            var mob=v.mob();
            v.age=v.time(mob);
            String reason=null;
            if(v.age>=v.clip.duration)reason="lifetime";
            else if(v.binding!=null){
                if(mob==null&&clock()-v.p.gameTime()>1)reason="unload";
                else if(mob!=null&&!mob.isAlive())reason="death";
                else if(v.binding.stop().equals("impact")&&v.age+v.delay+v.p.tick()>=v.p.hit())reason="impact";
                else if(v.binding.mode().equals("follow")&&mob!=null){
                    if(mob.animationClip().equals(v.p.clip()))v.anchor=mob.pose(partial).socket(v.p.socket());
                    else if(clock()-v.p.gameTime()>1)reason="clip_change";
                }
            }
            if(reason!=null){it.remove();v.dispose();v.note("stopped",reason,0);}
        }
        stats();
    }
    private static void render(RenderLevelStageEvent event){
        if(event.getStage()!=RenderLevelStageEvent.Stage.AFTER_PARTICLES)return;
        ensureScene();
        if(scene==null)return;
        frame++;
        float partial=scene.tickRateManager().isFrozen()?0:event.getPartialTick().getGameTimeDeltaPartialTick(false);
        update(partial);
        if(active.isEmpty())return;
        var buffers=Minecraft.getInstance().renderBuffers().bufferSource();
        var type=RenderType.debugQuads();
        var mesh=new ClipMesh(buffers.getBuffer(type),event.getPoseStack(),event.getCamera());
        Map<Live,Integer> submitted=new LinkedHashMap<>();
        for(Live v:active.values()){
            if(v.age<0)continue;
            var pos=v.anchor.position();
            if(v.binding!=null&&v.binding.mode().equals("follow")&&v.mob()==null)continue;
            if(event.getCamera().getPosition().distanceToSqr(pos)>RANGE*RANGE){
                v.dispose();v.tried=false;v.cull("distance");continue;
            }
            if(!event.getFrustum().isVisible(new AABB(pos,pos).inflate(5))){v.cull("frustum");continue;}
            int before=mesh.count(),left=MAX_VERTICES-before;
            if(left<128){v.cull("vertex_budget");continue;}
            v.culled="";
            mesh.bind(v.anchor,Math.min(left,48000));
            if(!v.nativeEffect())v.clip.draw(v.age+partial,mesh);
            else if((int)v.age==v.firstVisibleAge && v.age<3 && v.p.signal().equals("reef/impact")){
                // Vanilla adds Photon objects to the drawable queue on the next particle tick.
                // Bridge just the first visible tick, including a late client frame. Never replay the spray.
                v.clip.draw(v.age+partial,(track,mode,op,data)->{
                    if(track.id().equals("crest")||track.id().equals("flare"))mesh.emit(track,mode,op,data);
                });
            }
            if(v.p.signal().equals("reef/warn"))mesh.warning(v.p,v.age+partial);
            int drawn=mesh.count()-before;
            if(!v.drawn&&drawn>0)submitted.put(v,drawn);
        }
        buffers.endBatch(type);
        submitted.forEach((v,n)->{v.drawn=true;v.note("rendered","first_submit",n);});
    }
}
