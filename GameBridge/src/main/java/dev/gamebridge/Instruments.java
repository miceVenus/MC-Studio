package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.client.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.phys.*;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import static dev.gamebridge.Jsons.*;

/** Real local player input, measured in client ticks. Does not touch operating-system input. */
final class Instruments {
    private final ClientView view;
    private final GameBridge bridge;
    private final Telemetry telemetry;
    private final Map<KeyMapping,Long> held=new LinkedHashMap<>();
    private final Queue<Task> queue=new ArrayDeque<>();
    private Task current;
    private volatile boolean inputBusy;
    private final java.util.concurrent.atomic.AtomicInteger pendingInputs=new java.util.concurrent.atomic.AtomicInteger();
    boolean busy(){return pendingInputs.get()>0 || inputBusy;}
    private void updateBusy(){inputBusy=current!=null || !queue.isEmpty() || !held.isEmpty();}
    private long clock,started,end,jumpCount;
    private JsonObject before;
    private boolean airborne;
    private double peak;
    private record Task(String key,String action,JsonObject args,int target,JsonObject context,long expires) {}
    Instruments(ClientView view, GameBridge bridge){
        this.view=view;this.bridge=bridge;
        telemetry=new Telemetry(view,bridge);
        NeoForge.EVENT_BUS.addListener(this::pre);
        NeoForge.EVENT_BUS.addListener(this::draw);
        NeoForge.EVENT_BUS.addListener(this::jump);
    }
    private void jump(net.neoforged.neoforge.event.entity.living.LivingEvent.LivingJumpEvent event){
        // The integrated server also emits this event. Count only the local player's ground jumps.
        if(event.getEntity() instanceof net.minecraft.client.player.LocalPlayer local &&
                local==Minecraft.getInstance().player && view.entered) jumpCount++;
    }
    private void motion(Minecraft mc,JsonObject row){
        var p=mc.player;
        row.addProperty("autoJump",mc.options.autoJump().get());
        row.addProperty("jumpCount",jumpCount);
        row.addProperty("horizontalCollision",p.horizontalCollision);
        row.addProperty("verticalCollision",p.verticalCollision);
        row.addProperty("verticalCollisionBelow",p.verticalCollisionBelow);
        row.addProperty("headCollision",p.verticalCollision && !p.verticalCollisionBelow);
        row.addProperty("eyeHeight",p.getEyeHeight());
        row.addProperty("pose",lower(p.getPose()));
        row.add("worldEye",GSON.toJsonTree(vec(p.getEyePosition())));
    }
    private final Map<UUID,JsonObject> rendered=new HashMap<>();
    private void draw(net.neoforged.neoforge.client.event.RenderLivingEvent.Post<?,?> event){
        var e=event.getEntity();
        if(!view.entered || bridge.lab==null) return;
        if(view.bench.draw(e,event.getRenderer().getModel()))return;
        if(rendered.size()>1024) rendered.clear();
        rendered.put(e.getUUID(),obj("renderer",event.getRenderer().getClass().getName(),
            "model",event.getRenderer().getModel().getClass().getName(),"frame",view.frameNumber()+1,
            "pose",lower(e.getPose()),"age",e.tickCount,"visible",!e.isInvisible()));
    }
    void visual(String key,JsonObject data){
        var mc=Minecraft.getInstance();
        mc.execute(()->{
            try{
                check(mc.level!=null && mc.level.dimension().location().toString().equals(str(data,"dimension")),"Client dimension mismatch");
                for(var element:data.getAsJsonArray("entities")){
                    var row=element.getAsJsonObject();
                    var e=mc.level.getEntity(row.get("network").getAsInt());
                    if(e==null || !e.getStringUUID().equals(str(row,"uuid"))) {row.add("client",obj("tracked",false));continue;}
                    var draw=rendered.get(e.getUUID());
                    var detail=obj("tracked",true,"worldPos",vec(e.position()),"pose",lower(e.getPose()),
                        "width",e.getBbWidth(),"height",e.getBbHeight(),"lastDraw",draw,
                        "recentDraw",draw!=null && draw.get("frame").getAsLong()>=view.frameNumber()-2);
                    var adapter=bridge.plugins.get(BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).getNamespace());
                    if(adapter!=null) try {detail.add("visual",adapter.apply(e,obj("action","visual")));}
                    catch(RuntimeException ex){detail.addProperty("visualUnavailable",true);}
                    row.add("client",detail);
                }
                data.addProperty("clientFrame",view.frameNumber());
                bridge.reply(key,data);
            }catch(Exception e){bridge.fail(key,e.toString());}
        });
    }
    void probe(String key,JsonObject data){
        var mc=Minecraft.getInstance();
        mc.execute(()->{
            data.addProperty("ready",mc.level!=null && mc.player!=null && mc.gameMode!=null &&
                mc.screen==null && mc.getOverlay()==null && mc.getCameraEntity()==mc.player &&
                mc.level.dimension().location().toString().equals(str(data,"dimension")) &&
                mc.level.hasChunkAt(mc.player.blockPosition()) && mc.player.position().distanceToSqr(xyz(data,"worldPos",30000000))<4);
            data.add("held",GSON.toJsonTree(held.keySet().stream().map(KeyMapping::getName).toList()));
            if(mc.player!=null) motion(mc,data);
            bridge.reply(key,data);
        });
    }
    void request(String key,String op,JsonObject args,Lab lab,long expires){
        var mc=Minecraft.getInstance();
        int target=args.has("target")?lab.find(str(args,"target")).getId():-1;
        var ctx=lab.context();
        var snapshot=op.equals("observe")?lab.status():new JsonObject();
        if(op.equals("observe")){
            int count=0;for(var entity:lab.level.getAllEntities()) count++;
            snapshot.addProperty("entities",count);
            snapshot.addProperty("tps",bridge.tps());
            snapshot.addProperty("sampling","server ticks per wall second including frozen updates");
        }
        boolean input=op.equals("input");
        if(input) pendingInputs.incrementAndGet();
        mc.execute(()->{
            try {
                if(input && "clear".equals(opt(args,"action",""))){
                    clear();bridge.reply(key,obj("cleared",true,"context",ctx));return;
                }
                check(mc.level!=null && mc.player!=null,"No client level");
                if(op.equals("settings")){
                    if(args.has("particles"))mc.options.particles().set(net.minecraft.client.ParticleStatus.valueOf(str(args,"particles").toUpperCase(Locale.ROOT)));
                    if(args.has("hud"))mc.options.hideGui=!flag(args,"hud",false);
                    if(args.has("autoJump"))mc.options.autoJump().set(flag(args,"autoJump",false));
                    bridge.reply(key,obj("particles",lower(mc.options.particles().get()),"hud",!mc.options.hideGui,
                        "autoJump",mc.options.autoJump().get(),"context",ctx));
                    return;
                }
                if(op.equals("observe")){
                    var result=telemetry.read(mc,args,snapshot);
                    result.add("player",player(mc));
                    result.add("context",ctx);
                    bridge.reply(key,result);
                    return;
                }
                String action=str(args,"action");
                if(action.equals("keys")) {
                    bridge.reply(key,obj("keys",Arrays.stream(mc.options.keyMappings).map(KeyMapping::getName).toList(),"context",ctx));return;
                }
                check(queue.size()<8,"Input queue full");
                queue.add(new Task(key,action,args,target,ctx,expires));
                updateBusy();
            }catch(Exception e){bridge.fail(key,e.toString());}
            finally{if(input) pendingInputs.decrementAndGet();}
        });
    }
    private KeyMapping key(Minecraft mc,String name){
        String id=name.startsWith("key.")?name:"key."+name;
        for(var k:mc.options.keyMappings) if(k.getName().equals(id)) return k;
        throw new IllegalArgumentException("No mapping "+id+". Use input keys.");
    }
    private void release(KeyMapping k){
        k.setDown(false);
        held.remove(k);
    }
    void clear(){
        for(var k:List.copyOf(held.keySet())) release(k);
        if(current!=null) bridge.fail(current.key,"Input interrupted");
        current=null;
        while(!queue.isEmpty()) bridge.fail(queue.remove().key,"Input queue cleared");
        updateBusy();
    }
    static JsonObject hit(Minecraft mc){
        var h=mc.hitResult;
        if(h==null) return obj("kind","unknown");
        var data=obj("kind",lower(h.getType()),"worldPos",vec(h.getLocation()));
        if(h instanceof EntityHitResult r){
            var e=r.getEntity();
            data.addProperty("uuid",e.getStringUUID());
            data.addProperty("type",Lab.type(e));
        } else if(h instanceof BlockHitResult r && h.getType()==HitResult.Type.BLOCK){
            data.add("block",GSON.toJsonTree(CheckedTemplate.point(r.getBlockPos())));
            data.addProperty("face",lower(r.getDirection()));
            data.addProperty("type",BuiltInRegistries.BLOCK.getKey(mc.level.getBlockState(r.getBlockPos()).getBlock()).toString());
        }
        return data;
    }
    private JsonObject player(Minecraft mc){
        var p=mc.player;
        var main=p.getMainHandItem();
        var off=p.getOffhandItem();
        var row=obj("worldPos",vec(p.position()),"uuid",p.getStringUUID(),"hp",p.getHealth(),"yaw",p.getYRot(),"pitch",p.getXRot(),
            "using",p.isUsingItem(),"useTicks",p.getTicksUsingItem(),"blocking",p.isBlocking(),"sprinting",p.isSprinting(),
            "onGround",p.onGround(),"flying",p.getAbilities().flying,"passenger",p.isPassenger(),
            "main",BuiltInRegistries.ITEM.getKey(main.getItem()).toString(),"mainCount",main.getCount(),
            "off",BuiltInRegistries.ITEM.getKey(off.getItem()).toString(),"offCount",off.getCount(),
            "held",held.keySet().stream().map(KeyMapping::getName).toList(),"crosshair",hit(mc));
        motion(mc,row);
        return row;
    }
    private void pre(ClientTickEvent.Pre event){
        var mc=Minecraft.getInstance();
        if(!view.entered) return;
        clock++;
        for(var k:List.copyOf(held.keySet())) if(held.get(k)<=clock) release(k);
        if(current!=null || queue.isEmpty()){updateBusy();return;}
        var t=queue.remove();
        try{
            check(mc.level!=null && mc.player!=null && mc.level.dimension().location().toString().equals(str(t.context,"dimension")),"Wrong client dimension");
            check(System.currentTimeMillis()<t.expires-100,"Input expired");
            var a=t.args;
            var p=mc.player;
            String action=t.action;
            boolean click=action.equals("click");
            boolean isKey=Set.of("press","hold","release","click").contains(action);
            check(isKey || action.equals("aim") || action.equals("crosshair"),"Unknown input action");
            if(!action.equals("release") && !action.equals("crosshair")){
                check(mc.screen==null && mc.getOverlay()==null,"Screen blocks player input");
                check(mc.getCameraEntity()==p,"Use camera mode=first for real player input");
            }
            int duration=integer(a,"ticks",1,1200,1);
            check(System.currentTimeMillis()+duration*50L<t.expires,"Insufficient request timeout for input");
            if(t.target>=0 || a.has("pos") || a.has("worldPos")){
                Vec3 aim;
                Entity target=t.target>=0?mc.level.getEntity(t.target):null;
                BlockPos block=null;
                if(t.target>=0){
                    check(target!=null,"Target not tracked by client");
                    aim=target.getBoundingBox().getCenter();
                }else{
                    block=a.has("worldPos")?BlockPos.containing(xyz(a,"worldPos",30000000)):Arena.at(a,"pos");
                    var shape=mc.level.getBlockState(block).getShape(mc.level,block);
                    aim=shape.isEmpty()?Vec3.atCenterOf(block):shape.bounds().move(block).getCenter();
                }
                var v=aim.subtract(p.getEyePosition());
                p.setYRot((float)Math.toDegrees(Math.atan2(-v.x,v.z)));
                p.setXRot((float)-Math.toDegrees(Math.atan2(v.y,v.horizontalDistance())));
                p.yRotO=p.getYRot();p.xRotO=p.getXRot();
                mc.gameRenderer.pick(1);
                if(flag(a,"requireHit",!action.equals("aim"))) {
                    boolean found=target!=null?mc.hitResult instanceof EntityHitResult e && e.getEntity()==target:
                            mc.hitResult instanceof BlockHitResult b && b.getType()==HitResult.Type.BLOCK && b.getBlockPos().equals(block);
                    check(found,"Target out of reach or blocked. Crosshair: "+hit(mc));
                }
            } else if(action.equals("aim")){
                p.setYRot((float)num(a,"yaw",-360,360,p.getYRot()));
                p.setXRot((float)num(a,"pitch",-90,90,p.getXRot()));
                p.yRotO=p.getYRot();p.xRotO=p.getXRot();
                mc.gameRenderer.pick(1);
            }
            before=player(mc);
            if(isKey){
                String mapping=click?switch(opt(a,"button","right")){case "left"->"attack";case "right"->"use";default->throw new IllegalArgumentException("left or right required");}:str(a,"key");
                KeyMapping k=key(mc,mapping);
                if(action.equals("release")) release(k);
                else {
                    check(!k.isUnbound(),"Key not bound");
                    k.setDown(true);
                    held.put(k,action.equals("press")?Long.MAX_VALUE:clock+duration);
                    KeyMapping.click(k.getKey());
                }
            }
            started=clock;
            end=clock+(action.equals("hold")||click?duration:1)-1;
            peak=p.getY();airborne=false; current=t;
        }catch(Exception e){updateBusy();bridge.fail(t.key,e.toString());}
    }
    void tick(Minecraft mc){
        telemetry.tick(mc);
        if(current==null) return;
        var t=current;
        if(System.currentTimeMillis()>=t.expires || !mc.level.dimension().location().toString().equals(str(t.context,"dimension"))){
            clear();return;
        }
        peak=Math.max(peak,mc.player.getY());
        airborne|=!mc.player.onGround();
        if(clock<end) return;
        current=null;
        try{
            var result=obj("action",t.action,"clock","client","start",started,"end",clock,"frames",view.frameNumber(),
                      "context",t.context,"before",before,"after",player(mc),"peakY",peak,"airborne",airborne);
            for(var k:List.copyOf(held.keySet())) if(held.get(k)<=clock+1) release(k);
            var row=result.deepCopy();row.addProperty("event","client.input");row.add("request",t.args);
            view.observe("gamebridge",mc.player,row);
            updateBusy();
            bridge.reply(t.key,result);
        }catch(Exception e){updateBusy();bridge.fail(t.key,e.toString());}
    }
}
