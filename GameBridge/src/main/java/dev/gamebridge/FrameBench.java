package dev.gamebridge;

import com.google.gson.*;
import java.lang.management.ManagementFactory;
import java.util.*;
import net.minecraft.client.Minecraft;
import net.minecraft.world.entity.LivingEntity;
import org.lwjgl.opengl.*;
import static dev.gamebridge.Jsons.*;

/** One bounded window in the isolated client JVM. No sampling thread or synchronous GPU readbacks. */
public final class FrameBench {
    private static final String GLOW="entitystudio.benchmark.glowOff",ANIM="entitystudio.benchmark.animationOff";
    private static final String MEASURE="entitystudio.benchmark.measure",TIER="entitystudio.benchmark.tier";
    private static boolean particles;
    public static boolean hideParticles(){return particles;}
    private final GameBridge bridge;
    private final ClientView view;
    private volatile Job current;
    private volatile boolean scheduled;
    boolean busy(){return scheduled || current!=null;}
    private volatile Job sampling;
    private Job serverJob;
    private long serverBegin;
    FrameBench(GameBridge bridge,ClientView view){this.bridge=bridge;this.view=view;}

    void serverStart(){
        serverJob=sampling;
        if(serverJob!=null)serverBegin=System.nanoTime();
    }
    void serverEnd(){
        if(serverJob!=null && serverJob==sampling)serverJob.mspt.add((System.nanoTime()-serverBegin)/1e6);
        serverJob=null;
    }

    void request(String key,JsonObject args,Lab lab,long expires){
        check(!busy(),"Already measuring");
        check(!lab.level.getServer().tickRateManager().isFrozen(),"Resume simulation before measuring");
        var ids=new HashSet<UUID>();
        for(var item:args.getAsJsonArray("subjects")){
            var entity=lab.find(item.getAsString());
            check(entity instanceof LivingEntity && ids.add(entity.getUUID()),"Expected unique living subjects");
        }
        var variant=opt(args,"variant","baseline");
        boolean scene=variant.equals("scene") || variant.equals("scene_fenced");
        check(scene ? ids.isEmpty() : !ids.isEmpty() && ids.size()<=128,
                "Use 1..128 living subjects, or variant=scene with an empty subject list");
        check(scene||Set.of("baseline","no_glow","no_animation","no_particles","no_lod").contains(variant)||variant.matches("lod_[0-7]"),"Unknown variant");
        var job=new Job(key,variant,ids,integer(args,"warmupMs",0,60000,2000),
                integer(args,"durationMs",500,120000,8000),expires);
        scheduled=true;
        Minecraft.getInstance().execute(()->{
            try{
                check(System.currentTimeMillis()<expires,"Expired benchmark");
                current=job;
                job.restore=view.benchCamera(args);
                job.init();
            }catch(RuntimeException ex){finish(ex);}
            finally{scheduled=false;}
        });
    }
    boolean draw(LivingEntity entity,Object model){
        Job j=current;
        if(j==null)return false;
        if(!entity.isInvisible()&&j.ids.contains(entity.getUUID())){
            j.drawn.add(entity.getUUID());
            if(j.models.add(model.getClass())){
                try{if(model.getClass().getField("BENCHMARK_API").getInt(null)!=1)j.supported=false;}
                catch(ReflectiveOperationException | RuntimeException ex){j.supported=false;}
                try{j.timers.put(model.getClass(),model.getClass().getField("benchmarkTimes"));}
                catch(ReflectiveOperationException | RuntimeException ex){j.timing=false;}
            }
            if(j.start!=0 && j.timing){
                try{
                    long[] times=(long[])j.timers.get(model.getClass()).get(model);
                    if(times.length<6 || times[5]==0){j.timing=false;return true;}
                    j.animation+=times[0];j.submission+=times[1];j.solved+=times[4];j.draws++;
                    j.tiers.merge((int)times[2],1L,Long::sum);
                    if(j.force>=0 && (times[2]!=j.force || times[3]<=1))j.supported=false;
                }catch(ReflectiveOperationException | RuntimeException ex){j.timing=false;}
            }
        }
        return true;
    }
    void pre(){
        var j=current;
        if(j==null)return;
        try{
            var mc=Minecraft.getInstance();
            check(System.currentTimeMillis()<j.expires-100 && mc.level!=null && mc.player!=null && !mc.isPaused(),
                    "Benchmark expired, paused or disconnected");
            j.waitForSlot();
            long now=System.nanoTime();
            if(now<j.ready)return;
            if(j.start==0){
                j.first=Stats.read();j.last=j.start=System.nanoTime();sampling=j;
            }else{
                j.frames.add((now-j.last)/1e6);
                j.seen.add(j.drawn.size());
                j.last=now;
                if(now-j.start>=j.duration||j.frames.size()>=120000){
                    finish(null);
                    return;
                }
            }
            j.drawn.clear();
            j.beginGpu();
        }catch(RuntimeException ex){finish(ex);}
    }
    void post(){
        var j=current;
        if(j!=null && j.pending>=0){
            GL33.glQueryCounter(j.queries[j.pending+1],GL33.GL_TIMESTAMP);
            j.busy[j.pending/2]=true;j.pending=-1;
        }
        if(j!=null && j.fences!=null){
            j.fences[j.slot]=GL32.glFenceSync(GL32.GL_SYNC_GPU_COMMANDS_COMPLETE,0);
            j.slot=1-j.slot;
        }
    }
    private void finish(Exception error){
        Job j=current;
        if(j==null)return;
        current=null;sampling=null;
        JsonObject result=null;
        try{
            if(error==null)result=j.result();
        }catch(RuntimeException ex){error=ex;}
        finally{
            particles=false;
            if(j.oldCap>=0)Minecraft.getInstance().getWindow().setFramerateLimit(j.oldCap);
            restore(GLOW,j.priorGlow);
            restore(ANIM,j.priorAnim);
            restore(MEASURE,j.priorMeasure);
            restore(TIER,j.priorTier);
            if(j.queries!=null)GL15.glDeleteQueries(j.queries);
            if(j.fences!=null)for(long fence:j.fences)if(fence!=0)GL32.glDeleteSync(fence);
            if(j.restore!=null)j.restore.run();
        }
        if(error==null)bridge.reply(j.key,result);else bridge.fail(j.key,error.toString());
    }
    private static void restore(String k,String v){if(v==null)System.clearProperty(k);else System.setProperty(k,v);}

    private record Stats(long cpu,long renderCpu,long allocation,long renderAllocation,long gc,long pause,long heap) {
        static Stats read(){
            var os=ManagementFactory.getOperatingSystemMXBean();
            long cpu=os instanceof com.sun.management.OperatingSystemMXBean ext?ext.getProcessCpuTime():-1;
            var threads=ManagementFactory.getThreadMXBean();
            long render=threads.isCurrentThreadCpuTimeSupported()&&threads.isThreadCpuTimeEnabled()?threads.getCurrentThreadCpuTime():-1;
            long allocated=-1,threadAlloc=-1;
            if(threads instanceof com.sun.management.ThreadMXBean ext && ext.isThreadAllocatedMemorySupported()&&ext.isThreadAllocatedMemoryEnabled()){
                allocated=ext.getTotalThreadAllocatedBytes();threadAlloc=ext.getCurrentThreadAllocatedBytes();
            }
            long gc=0,pause=0;
            for(var bean:ManagementFactory.getGarbageCollectorMXBeans()){
                long n=bean.getCollectionCount(),ms=bean.getCollectionTime();
                gc=gc<0||n<0?-1:gc+n;
                pause=pause<0||ms<0?-1:pause+ms;
            }
            return new Stats(cpu,render,allocated,threadAlloc,gc,pause,ManagementFactory.getMemoryMXBean().getHeapMemoryUsage().getUsed());
        }
        private static Long delta(long b,long a){return a<0||b<a?null:b-a;}
        JsonObject since(Stats a){
            return obj("processCpuNs",delta(cpu,a.cpu),"renderCpuNs",delta(renderCpu,a.renderCpu),
                "allocatedBytes",delta(allocation,a.allocation),"renderAllocatedBytes",delta(renderAllocation,a.renderAllocation),
                "gcCount",delta(gc,a.gc),"gcMs",delta(pause,a.pause),"heapBefore",a.heap,"heapAfter",heap);
        }
    }

    private static final class Job {
        final String key,variant;
        final String priorMeasure=System.getProperty(MEASURE),priorTier=System.getProperty(TIER);
        final int force;
        final Map<Class<?>,java.lang.reflect.Field> timers=new HashMap<>();
        final Map<Integer,Long> tiers=new TreeMap<>();
        boolean timing=true;
        long animation,submission,solved,draws;
        final String priorGlow=System.getProperty(GLOW),priorAnim=System.getProperty(ANIM);
        final Set<UUID> ids,drawn=new HashSet<>();
        final Set<Class<?>> models=new HashSet<>();
        final int warm;
        final long duration,expires;
        final List<Double> frames=new ArrayList<>(),gpu=new ArrayList<>();
        final List<Double> mspt=Collections.synchronizedList(new ArrayList<>());
        int oldCap=-1;
        final List<Integer> seen=new ArrayList<>();
        final boolean[] busy=new boolean[16];
        boolean supported=true;
        long ready,start,last;
        int pending=-1;
        int[] queries;
        long[] fences;
        int slot;
        Stats first;
        Runnable restore;
        Job(String key,String variant,Set<UUID> ids,int warm,int ms,long expires){
            force=variant.equals("no_lod")?0:variant.startsWith("lod_")?Integer.parseInt(variant.substring(4)):-1;
            this.key=key;this.variant=variant;this.ids=ids;this.warm=warm;
            this.duration=ms*1_000_000L;this.expires=expires;
        }
        void init(){
            if(variant.equals("scene_fenced")){
                check(GL.getCapabilities().OpenGL32,"scene_fenced needs OpenGL 3.2");
                fences=new long[2];
            }
            var window=Minecraft.getInstance().getWindow();
            oldCap=window.getFramerateLimit();
            window.setFramerateLimit(net.minecraft.client.Options.UNLIMITED_FRAMERATE_CUTOFF);
            System.setProperty(GLOW,Boolean.toString(variant.equals("no_glow")));
            System.setProperty(ANIM,Boolean.toString(variant.equals("no_animation")));
            System.setProperty(MEASURE,"true");
            System.setProperty(TIER,Integer.toString(force));
            particles=variant.equals("no_particles");
            if(GL.getCapabilities().OpenGL33){
                queries=new int[busy.length*2];
                GL15.glGenQueries(queries);
            }
            ready=System.nanoTime()+warm*1_000_000L;
        }
        // Optional scene-only control for drivers that queue many frames then block a single swap.
        // Leave both vanilla pacing and existing entity measurements untouched unless explicitly selected.
        void waitForSlot(){
            if(fences==null || fences[slot]==0)return;
            int result=GL32.glClientWaitSync(fences[slot],GL32.GL_SYNC_FLUSH_COMMANDS_BIT,1_000_000_000L);
            check(result==GL32.GL_ALREADY_SIGNALED || result==GL32.GL_CONDITION_SATISFIED,
                "GPU did not complete a scene frame in 1 second");
            GL32.glDeleteSync(fences[slot]);
            fences[slot]=0;
        }
        int drain(){
            if(queries==null)return -1;
            int free=-1;
            for(int i=0;i<busy.length;i++){
                if(busy[i] && GL15.glGetQueryObjecti(queries[2*i+1],GL15.GL_QUERY_RESULT_AVAILABLE)!=0){
                    long begin=GL33.glGetQueryObjecti64(queries[2*i],GL15.GL_QUERY_RESULT);
                    long end=GL33.glGetQueryObjecti64(queries[2*i+1],GL15.GL_QUERY_RESULT);
                    if(end>begin)gpu.add((end-begin)/1e6);
                    busy[i]=false;
                }
                if(!busy[i])free=2*i;
            }
            return free;
        }
        void beginGpu(){
            pending=drain();
            if(pending>=0)GL33.glQueryCounter(queries[pending],GL33.GL_TIMESTAMP);
        }
        JsonObject result(){
            var counters=Stats.read().since(first);
            drain();
            var mc=Minecraft.getInstance();
            var variantOk=variant.equals("scene")||variant.equals("scene_fenced")||variant.equals("baseline")||variant.equals("no_particles")||(!models.isEmpty()&&supported);
            boolean measured=timing && draws>0;
            if(force>=0 && !measured)variantOk=false;
            return obj("variant",variant,"supported",variantOk,"expected",ids.size(),"seen",seen,
                "modelTiming",measured?obj("animationNs",animation,"submissionNs",submission,
                    "draws",draws,"solves",solved,"tiers",tiers):null,
                "framesMs",frames,"gpuMs",gpu,"gpuTimer",queries!=null,"serverMspt",List.copyOf(mspt),"jvm",counters,
                "warmupMs",warm,"elapsedMs",(last-start)/1e6,"requestedMs",duration/1_000_000,
                "modelClasses",models.stream().map(Class::getName).sorted().toList(),
                "width",mc.getWindow().getWidth(),"height",mc.getWindow().getHeight(),"fov",mc.options.fov().get(),
                "vsync",mc.options.enableVsync().get(),"originalFpsCap",oldCap,"fpsCap",mc.getWindow().getFramerateLimit(),
                "gpu",GL11.glGetString(GL11.GL_RENDERER),"java",System.getProperty("java.version"));
        }
    }
}
