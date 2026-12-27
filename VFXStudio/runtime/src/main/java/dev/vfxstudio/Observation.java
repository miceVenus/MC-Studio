package dev.vfxstudio;

import com.google.gson.*;
import java.util.*;
import java.util.function.*;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.phys.Vec3;
import net.neoforged.fml.*;
import net.neoforged.fml.event.lifecycle.InterModEnqueueEvent;
import net.neoforged.neoforge.network.PacketDistributor;

/** Optional in-process observer. Ordinary gameplay has no debug channel or disk log. */
public final class Observation {
    private static final ArrayDeque<JsonObject> rows=new ArrayDeque<>();
    private static final LinkedHashMap<String,Signal> sent=new LinkedHashMap<>();
    private static volatile BiConsumer<Entity,JsonObject> trace;
    private static volatile BiConsumer<Entity,JsonObject> clientTrace;
    private static volatile long frame;
    private static volatile String observer="";
    private static volatile int active;
    private static long sequence;
    private static int token;
    public static volatile Consumer<String> stopPreview=ignored->{};
    private static final List<String> actions=List.of("status","events","replay","preview","stop");
    static void connect(InterModEnqueueEvent e) {
        if (System.getProperty("gamebridge.session")==null||!ModList.get().isLoaded("gamebridge"))return;
        Function<BiConsumer<Entity,JsonObject>, BiFunction<Entity,JsonObject,JsonObject>> provider=
            callback->{trace=callback;return Observation::request;};
        Function<BiConsumer<Entity,JsonObject>, BiFunction<Entity,JsonObject,JsonObject>> clientProvider=
            callback->{clientTrace=callback;return (entity,args)->query(text(args,"action"),args);};
        InterModComms.sendTo("gamebridge","lab.v1",()->provider);
        InterModComms.sendTo("gamebridge","lab.client.v1",()->clientProvider);
        InterModComms.sendTo("gamebridge","lab.capabilities.v1",()->object(
            "version",1,"spaces",List.of("world","entity","bone"),"actions",actions,
            "limits",object("observer","local integrated test client","queryMax",512,"history",4096,
            "replay","previously sent presentation only","stop","preview only")));
    }
    static JsonObject object(Object... args){
        var out=new JsonObject();
        for(int i=0;i<args.length;i+=2)out.add((String)args[i],ReefPack.JSON.toJsonTree(args[i+1]));
        return out;
    }
    static String text(JsonObject json,String k){return json.has(k)?json.get(k).getAsString():"";}
    static synchronized void reset(){
        rows.clear();sent.clear();sequence=0;frame=0;active=0;token=0;observer="";
    }
    public static void stats(long number,String user,int playing) {
        frame=number;observer=user;active=playing;
    }
    private static synchronized void append(JsonObject row){
        row.addProperty("seq",++sequence);rows.addLast(row);
        if(rows.size()>4096)rows.removeFirst();
    }
    public static void record(Entity subject, Signal packet, String kind, String reason,
                              long observed, long renderFrame, int count, String viewer,
                              double[] pos, double[][] axes, double age, int vertices) {
        if(trace==null&&clientTrace==null)return;
        JsonObject row=ReefPack.JSON.toJsonTree(packet).getAsJsonObject();
        row.addProperty("event","vfx."+kind);row.addProperty("reason",reason);
        row.addProperty("active",count);row.addProperty("observer",viewer);
        row.addProperty("renderFrame",renderFrame);row.addProperty("observedGameTime",observed);
        row.addProperty("instanceId",packet.instanceId());row.addProperty("age",age);
        row.addProperty(kind.equals("populated")?"particles":"vertices",vertices);row.addProperty("track","fx");
        row.addProperty("action",packet.signal());row.addProperty("space","world");
        row.addProperty("entityRevision",VfxStudio.PACK.entityRevision());
        row.add("cue",object("id",packet.cueId(),"tick",packet.sourceTick()));
        row.add("position",ReefPack.JSON.toJsonTree(pos));row.add("axes",ReefPack.JSON.toJsonTree(axes));
        append(row);
        var sink=kind.equals("sent")?trace:clientTrace;
        if(sink!=null&&subject!=null)sink.accept(subject,row.deepCopy());
    }
    static void sent(Entity subject,Signal packet){
        if(trace==null)return;
        sent.put(packet.instanceId(),packet);
        if(sent.size()>1024)sent.remove(sent.keySet().iterator().next());
        record(subject,packet,"sent",packet.reason(),packet.gameTime(),-1,-1,"",packet.position(),packet.axes(),0,0);
    }
    private static synchronized JsonObject query(String action,JsonObject args){
        var result=object("version",1,"revision",VfxStudio.PACK.revision(),"session",VfxStudio.session(),
            "observer",observer,"renderFrame",frame,"active",active,"lastSeq",sequence,
            "firstSeq",rows.isEmpty()?0:rows.getFirst().get("seq").getAsLong());
        if(action.equals("status")){
            result.add("effects",ReefPack.JSON.toJsonTree(VfxStudio.PACK.effects()));
            result.add("actions",ReefPack.JSON.toJsonTree(actions));
        }else if(action.equals("events")){
            long after=args.has("after")?args.get("after").getAsLong():0;
            int limit=Math.clamp(args.has("limit")?args.get("limit").getAsInt():512,1,512);
            var data=new JsonArray();
            long cursor=after;
            for(var row:rows){
                if(row.get("seq").getAsLong()<=after)continue;
                if(data.size()>=limit)break;
                cursor=row.get("seq").getAsLong();
                data.add(row.deepCopy());
            }
            result.add("rows",data);result.addProperty("next",cursor);
            result.addProperty("truncated",!rows.isEmpty()&&after+1<rows.getFirst().get("seq").getAsLong());
        }else throw new IllegalArgumentException("Only status and events can be read from the client");
        return result;
    }
    private static JsonObject request(Entity subject,JsonObject a){
        String action=text(a,"action");
        if(action.equals("events")||action.equals("status"))return query(action,a);
        var server=Objects.requireNonNull(subject.getServer());
        ServerPlayer player=server.getPlayerList().getPlayer(UUID.fromString(observer));
        if(player==null||!text(a,"observer").isEmpty()&&!observer.equals(text(a,"observer")))
            throw new IllegalArgumentException("The observation client is not available");
        if(action.equals("replay")){
            String entity=text(a,"entityUUID");
            if(entity.isEmpty())entity=subject.getStringUUID();
            int cast=a.get("cast").getAsInt();
            for(var p:sent.values()){
                if(p.entityUUID().toString().equals(entity)&&p.cast()==cast&&p.clip().equals(text(a,"clip"))
                  &&p.cueId().equals(text(a,"cueId"))&&p.source().equals("combat")&&p.reason().isEmpty()){
                    PacketDistributor.sendToPlayer(player,p);
                    return object("replayed",true,"instanceId",p.instanceId(),"source","presentation-only");
                }
            }
            throw new IllegalArgumentException("No matching visual packet in this session");
        }
        if(action.equals("preview")){
            String effect=text(a,"effect");
            if(VfxStudio.PACK.get(effect)==null)throw new IllegalArgumentException("Missing effect "+effect);
            Vec3 pos=subject.position();
            if(a.has("worldPos"))pos=Signal.vector(ReefPack.JSON.fromJson(a.get("worldPos"),double[].class));
            if(a.has("socket")&&subject instanceof dev.entitystudio.StudioMob mob)pos=mob.socket(text(a,"socket"),0).position();
            var packet=Signal.preview(player.getUUID(),player.level().dimension().location().toString(),
                      effect,++token,player.level().getGameTime(),pos);
            PacketDistributor.sendToPlayer(player,packet);
            sent(player,packet);
            return object("instanceId",packet.instanceId(),"revision",packet.revision(),"source","preview",
                          "start",packet.gameTime(),"end",packet.gameTime()+VfxStudio.PACK.get(effect).duration);
        }
        if(action.equals("stop")){
            String id=text(a,"instanceId");
            if(!sent.containsKey(id)||!sent.get(id).source().equals("preview"))throw new IllegalArgumentException("Only a preview can be stopped");
            stopPreview.accept(id);
            return object("requested",true,"source","preview","instanceId",id);
        }
        throw new IllegalArgumentException("Unsupported action "+action);
    }
}
