package studio.embed;

import java.io.*;
import java.util.*;
import java.util.function.*;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.renderer.RenderType;
import net.minecraft.world.phys.Vec3;
import net.neoforged.neoforge.client.event.*;
import net.neoforged.neoforge.common.NeoForge;

/** Install once on a physical client. Call playback methods on its game thread. */
public final class VfxPlayer implements AutoCloseable {
    public static final int SYNC_TICK=__CUE__, DEFAULT_EVENT_TICKS=__TICKS__;
    public static final String ASSET="__ASSET__";
    private static final Set<String> BEAMS=Set.of(__BEAMS__);
    /** Counts submitted vertices. Screen visibility requires a separate camera observation. */
    public record BeamDraw(Object key, Object cast, String id, double tick, Vec3 origin, Vec3 endpoint,
                           int vertices, int warningVertices, boolean clippedByBudget) {}
    public record Pose(Vec3 position,Vec3 right,Vec3 up,Vec3 forward) {
        public static Pose at(Vec3 p){return new Pose(p,new Vec3(1,0,0),new Vec3(0,1,0),new Vec3(0,0,1));}
    }
    /** Sample once per frame. A missing owner returns null and interrupts the effect. */
    @FunctionalInterface public interface Follow {Function<String,Pose> sample(float partial);}
    public static Follow fixed(Vec3 p){
        var pose=Pose.at(p);return ignored->name->pose;
    }
    private static final class Instance {
        final VfxClip clip;
        final HelixBeam beam;
        final Object group;
        final long start;
        final EventClock clock;
        Follow owner;
        Map<String,Pose> poses=new HashMap<>();
        double last=-1;
        Instance(VfxClip clip,HelixBeam beam,Object group,Follow owner,long start,EventClock clock){
            this.clip=clip;this.beam=beam;
            this.group=Objects.requireNonNull(group);this.owner=Objects.requireNonNull(owner);
            this.start=start;this.clock=clock;
        }
        boolean update(float partial){
            if(owner==null)return true;
            var sample=owner.sample(partial);
            if(sample==null)return false;
            for(var name:beam==null?clip.bindings:beam.bindings){
                var pose=sample.apply(name);
                if(pose==null)return false;
                poses.put(name,pose);
            }
            return true;
        }
    }
    private record Warning(Object group,Vec3 center,long start,int ticks,Telegraph.Shape shape){}
    /** Legacy access to the selected default. Other clips are loaded on demand. */
    public final VfxClip clip;
    private final VfxCatalog catalog=new VfxCatalog();
    private final Map<String,HelixBeam> beams=new HashMap<>();
    private Consumer<BeamDraw> beamDraw=ignored->{};
    private final VfxCatalog.Entry selected;
    private final Map<Object,Instance> active=new LinkedHashMap<>();
    private final Map<Object,Warning> alerts=new LinkedHashMap<>();
    private final Consumer<RenderLevelStageEvent> renderer=this::render;
    private final Consumer<ClientPlayerNetworkEvent.LoggingOut> logout=e->reset(null);
    private final LongSupplier clock;
    private BiConsumer<Object,VfxClip.Marker> onMarker=(id,m)->{};
    private ClientLevel scene;
    private boolean closed;
    private int lastWarningVertices;
    public VfxPlayer(){this(()->Minecraft.getInstance().level.getGameTime());}
    public VfxPlayer(String name){this(()->Minecraft.getInstance().level.getGameTime(),name);}
    /** Supply the host's synchronized tick clock when it differs from ClientLevel.gameTime. */
    public VfxPlayer(LongSupplier clock){this(clock,ASSET);}
    /** Select a default by key, resource ID or exported /assets/... path. */
    public VfxPlayer(LongSupplier clock,String name){
        this.clock=Objects.requireNonNull(clock);
        selected=VfxCatalog.entry(name);
        clip=clip(name);
        NeoForge.EVENT_BUS.addListener(renderer);
        NeoForge.EVENT_BUS.addListener(logout);
    }
    private void reset(ClientLevel level){active.clear();alerts.clear();scene=level;lastWarningVertices=0;}
    private boolean ready(){
        if(closed)throw new IllegalStateException("Player closed");
        var level=Minecraft.getInstance().level;
        if(scene!=level)reset(level);
        return level!=null;
    }
    public int activeCount(){return active.size();}
    public long gameTime(){return clock.getAsLong();}
    public int warningCount(){return alerts.size();}
    public int warningVertices(){return lastWarningVertices;}
    public Pose pose(Object key,String binding){
        var instance=active.get(key);return instance==null?null:instance.poses.get(binding);
    }
    public void onMarker(BiConsumer<Object,VfxClip.Marker> consumer){onMarker=Objects.requireNonNull(consumer);}
    public void onBeamDraw(Consumer<BeamDraw> consumer){beamDraw=Objects.requireNonNull(consumer);}
    public VfxClip clip(String name){
        var value=catalog.load(name);
        if(BEAMS.contains(value.id))beams.computeIfAbsent(value.id,id->{
            String path=VfxCatalog.entry(id).asset().replaceFirst("\\.vfxclip$",".vfxbeam");
            try{
                var stream=VfxPlayer.class.getResourceAsStream(path);
                if(stream==null)throw new FileNotFoundException(path);
                var beam=HelixBeam.load(stream,id);
                if(beam.stop!=value.duration)throw new IOException("Mismatched beam and cue durations");
                return beam;
            }catch(IOException ex){throw new UncheckedIOException("Cannot load "+path,ex);}
        });
        return value;
    }
    public void preloadAll(){for(var e:VfxCatalog.ENTRIES)clip(e.key());}
    public EventClock timing(int ticks){return selected.timing(ticks);}
    public EventClock timing(String name,int ticks){return VfxCatalog.entry(name).timing(ticks);}
    public EventClock timing(String name){return VfxCatalog.entry(name).timing();}
    public boolean play(Object key,Vec3 point,long start){return play(selected.key(),key,point,start);}
    public boolean play(Object key,Object cast,Follow source,long start,EventClock timeline){
        return play(selected.key(),key,cast,source,start,timeline);
    }
    public boolean play(String name,Object key,Vec3 point,long start){
        if(BEAMS.contains(VfxCatalog.entry(name).id()))
            throw new IllegalArgumentException("A beam needs a Follow supplying both world endpoints");
        return play(name,key,key,fixed(point),start);
    }
    public boolean play(String name,Object key,Object cast,Follow source,long start){
        return play(name,key,cast,source,start,timing(name));
    }
    /** Keys identify live instances across the whole player. Cast groups may span multiple clips. */
    public boolean play(String name,Object key,Object cast,Follow source,long start,EventClock timeline){
        if(!ready()||active.containsKey(key)||active.size()>=128)return false;
        var entry=VfxCatalog.entry(name);
        if(timeline.sourceLength()!=entry.duration())throw new IllegalArgumentException("Wrong clip length for "+name);
        if(gameTime()-start>timeline.end())return false;
        var value=clip(name);
        var item=new Instance(value,beams.get(value.id),cast,source,start,timeline);
        if(!item.update(0))return false;
        active.put(Objects.requireNonNull(key),item);return true;
    }
    /** Freeze the most recently sampled world transforms and finish playback. */
    public boolean detach(Object key){
        var item=active.get(key);
        if(item==null)return false;
        item.owner=null;return true;
    }
    public boolean cancel(Object key){
        boolean found=active.remove(key)!=null;
        return alerts.remove(key)!=null||found;
    }
    public void interrupt(Object cast){
        active.values().removeIf(item->item.group.equals(cast));
        alerts.values().removeIf(item->item.group.equals(cast));
    }
    /** Use the same key and start tick for mask/radius updates without resetting the countdown. */
    public boolean warn(Object key,Object cast,Vec3 center,long start,int ticks,Telegraph.Shape shape){
        if(ticks<=0)throw new IllegalArgumentException("Non-positive warning duration");
        if(!ready()||gameTime()-start>=ticks||alerts.size()>=128&&!alerts.containsKey(key))return false;
        alerts.put(Objects.requireNonNull(key),new Warning(Objects.requireNonNull(cast),
                Objects.requireNonNull(center),start,ticks,Objects.requireNonNull(shape)));
        return true;
    }
    private void render(RenderLevelStageEvent e){
        if(e.getStage()!=RenderLevelStageEvent.Stage.AFTER_PARTICLES||!ready())return;
        lastWarningVertices=0;
        if(active.isEmpty()&&alerts.isEmpty())return;
        float partial=scene.tickRateManager().isFrozen()?0:e.getPartialTick().getGameTimeDeltaPartialTick(false);
        double now=gameTime()+(double)partial;
        var buffers=Minecraft.getInstance().renderBuffers().bufferSource();
        var type=RenderType.debugQuads();
        var out=buffers.getBuffer(type);
        var mat=e.getPoseStack().last();
        var eye=e.getCamera().getPosition();
        // Dedicated geometry path, independent of ParticleEngine, Photon and the user's particle setting.
        for(var it=alerts.values().iterator();it.hasNext();){
            var w=it.next();
            double age=now-w.start;
            if(age>=w.ticks){it.remove();continue;}
            if(age<0)continue;
            var at=w.center.subtract(eye);
            w.shape.draw(age/w.ticks,(x,y,z,color)->{
                out.addVertex(mat,(float)(at.x+x),(float)(at.y+y+.065),(float)(at.z+z)).setColor(color);
                lastWarningVertices++;
            });
        }
        var mesh=new ClipMesh(out,e.getPoseStack(),e.getCamera());
        var draws=new ArrayList<BeamDraw>();
        int beamVertices=0;
        var signals=new ArrayList<Map.Entry<Object,VfxClip.Marker>>();
        for(var it=active.entrySet().iterator();it.hasNext();){
            var entry=it.next();
            var effect=entry.getValue();
            double age=now-effect.start;
            if(age<0)continue;
            if(!effect.update(partial)){it.remove();continue;}
            double t=Math.max(effect.last,effect.clock.source(age));
            if(t>effect.last)effect.clip.crossed(effect.last,t,m->signals.add(Map.entry(entry.getKey(),m)));
            effect.last=t;
            if(age>=effect.clock.end()){it.remove();continue;}
            if(effect.beam!=null){
                var beam=effect.beam;
                var camera=new HelixBeam.Point(eye.x,eye.y,eye.z);
                int available=250000-beamVertices-mesh.count();
                int[] counts=new int[3];
                Telegraph.Vertex v=(x,y,z,color)->out.addVertex(mat,(float)(x-eye.x),
                        (float)(y-eye.y),(float)(z-eye.z)).setColor(color);
                beam.sample(t,name->{
                    var p=effect.poses.get(name).position();
                    return new HelixBeam.Point(p.x,p.y,p.z);
                },(layer,a,b,width,color)->{
                    if(counts[0]+HelixBeam.TUBE_VERTICES>available){counts[2]++;return;}
                    HelixBeam.tube(a,b,width,HelixBeam.cameraColor(camera,layer,a,b,width,color),v);
                    counts[0]+=HelixBeam.TUBE_VERTICES;
                    if(layer==HelixBeam.Layer.WARNING)counts[1]+=HelixBeam.TUBE_VERTICES;
                });
                beamVertices+=counts[0];
                lastWarningVertices+=counts[1];
                draws.add(new BeamDraw(entry.getKey(),effect.group,effect.clip.id,t,
                        effect.poses.get(beam.bindings.get(0)).position(),
                        effect.poses.get(beam.bindings.get(1)).position(),counts[0],counts[1],counts[2]>0));
                continue;
            }
            int budget=250000-beamVertices;
            if(mesh.count()>=budget)continue;
            effect.clip.draw(t,new VfxClip.Sink(){
                Pose current;
                public void emit(VfxClip.Track track,VfxClip.Mode mode,VfxClip.Op op,float[] data){
                    Pose next=effect.poses.get(track.binding());
                    if(next!=current){current=next;mesh.bind(current,budget-mesh.count());}
                    mesh.emit(track,mode,op,data);
                }
            });
        }
        buffers.endBatch(type);
        draws.forEach(beamDraw);
        for(var sig:signals)onMarker.accept(sig.getKey(),sig.getValue());
    }
    public void close(){
        if(closed)return;
        closed=true;reset(null);
        NeoForge.EVENT_BUS.unregister(renderer);
        NeoForge.EVENT_BUS.unregister(logout);
    }
}
