package dev.gamebridge;

import com.google.gson.JsonObject;
import dev.gamebridge.mixin.ViewAreaAccess;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import net.minecraft.client.Minecraft;
import net.minecraft.client.renderer.chunk.RenderRegionCache;
import net.minecraft.client.renderer.chunk.SectionRenderDispatcher.*;
import net.minecraft.core.*;
import net.minecraft.world.level.*;
import net.minecraft.world.level.block.state.BlockState;
import static dev.gamebridge.Jsons.*;

/** Optional terrain gate for a small frozen edit. All server reads stay on the server. */
final class ReviewFrame {
    private record Sample(BlockState state,int sky,int block) {
        static Sample at(Level level,BlockPos p) {
            return new Sample(level.getBlockState(p),level.getBrightness(LightLayer.SKY,p),level.getBrightness(LightLayer.BLOCK,p));
        }
    }
    private final String dimension;
    private final Set<BlockPos> sections=new LinkedHashSet<>();
    private final CompletableFuture<Map<BlockPos,Sample>> pending;
    private final Map<BlockPos,RenderSection> meshes=new LinkedHashMap<>();
    private boolean rebuilt;
    private long builtFrame=-1;

    ReviewFrame(Lab lab,JsonObject request) throws Exception {
        check(flag(lab.bridge.config,"extended",false) && !flag(lab.bridge.config,"reopen",false),"Review needs a fresh extended session");
        var cells=new ReviewBlocks(lab,request,false);
        var level=cells.level;
        dimension=str(request,"dimension");
        var points=new LinkedHashSet<BlockPos>();
        for(var p:cells.expected.keySet()){
            check(cells.expected.get(p)!=null,"Review frames require expected block states");
            points.add(p);
            for(var direction:Direction.values()){
                var q=p.relative(direction);
                if(level.isInWorldBounds(q)) points.add(q);
            }
        }
        var chunks=new HashSet<ChunkPos>();
        for(var p:points){
            sections.add(SectionPos.of(p).origin());
            chunks.add(new ChunkPos(p));
            check(level.getChunkSource().getChunkNow(p.getX()>>4,p.getZ()>>4)!=null,"Server chunk not loaded at "+p);
        }
        check(sections.size()<=64,"Review camera spans more than 64 sections");
        var engine=level.getChunkSource().getLightEngine();
        var tasks=chunks.stream().map(c->engine.waitForPendingTasks(c.x,c.z)).toArray(CompletableFuture[]::new);
        pending=CompletableFuture.allOf(tasks).thenApplyAsync(ignored->{
            ReviewBlocks.context(lab,request);
            var report=cells.compare();
            if(!report.get("ok").getAsBoolean())
                throw new IllegalStateException("Server state changed: "+report.getAsJsonArray("conflicts").get(0));
            var values=new LinkedHashMap<BlockPos,Sample>();
            for(var p:points){
                check(level.getChunkSource().getChunkNow(p.getX()>>4,p.getZ()>>4)!=null,"Server chunk unloaded at "+p);
                values.put(p,Sample.at(level,p));
            }
            return values;
        },level.getServer());
    }

    private String waitReason(Minecraft mc,long frame){
        var level=mc.level;
        if(!level.dimension().location().toString().equals(dimension)) return "client_dimension";
        if(!pending.isDone()) return "server_light_pending";
        var samples=pending.join();
        if(!level.isLightUpdateQueueEmpty() || level.getChunkSource().getLightEngine().hasLightWork())
            return "client_light_pending";
        for(var entry:samples.entrySet()){
            var p=entry.getKey();
            if(!level.hasChunkAt(p)) return "client_chunk_unloaded "+p;
            var actual=Sample.at(level,p);
            if(!actual.state.equals(entry.getValue().state)) return "client_block_mismatch "+p;
            if(!actual.equals(entry.getValue())) return "client_light_mismatch "+p+" expected "+entry.getValue()+" got "+actual;
        }
        var renderer=mc.levelRenderer;
        var view=((ViewAreaAccess)renderer).gamebridge$viewArea();
        if(view==null) return "no_view_area";
        meshes.clear();
        for(var section:view.sections)
            if(sections.contains(section.getOrigin())) meshes.put(section.getOrigin().immutable(),section);
        if(meshes.size()!=sections.size()) return "outside_camera_render_distance";
        for(var mesh:meshes.values())
            if(!mesh.hasAllNeighbors()) return "mesh_neighbors_unloaded "+mesh.getOrigin();

        if(!rebuilt){
            // Force a new compile even when the renderer had reported idle before the packet arrived.
            var dispatcher=renderer.getSectionRenderDispatcher();
            var regions=new RenderRegionCache();
            for(var mesh:meshes.values()){
                var old=mesh.getCompiled();
                dispatcher.rebuildSectionSync(mesh,regions);
                mesh.setNotDirty();
                dispatcher.uploadAllPendingUploads();
                var current=mesh.getCompiled();
                if(current==CompiledSection.UNCOMPILED || current==old && current!=CompiledSection.EMPTY)
                    return "mesh_compile_pending "+mesh.getOrigin();
            }
            rebuilt=true;
            builtFrame=frame;
            return "waiting_for_redraw";
        }
        for(var mesh:meshes.values())
            if(mesh.isDirty() || mesh.getCompiled()==CompiledSection.UNCOMPILED) return "mesh_dirty "+mesh.getOrigin();
        return null;
    }

    boolean ready(Minecraft mc,JsonObject report,long frame){
        String reason=waitReason(mc,frame);
        if(reason!=null && frame!=builtFrame) rebuilt=false;
        report.add("review",obj("ready",reason==null,"reason",reason,"rebuiltFrame",builtFrame,
            "sections",sections.size(),"samples",pending.isDone()?pending.join().size():0));
        return reason==null;
    }
}
