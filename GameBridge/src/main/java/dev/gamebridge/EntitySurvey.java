package dev.gamebridge;

import com.google.gson.*;
import com.mojang.serialization.JsonOps;
import net.minecraft.nbt.*;
import net.minecraft.world.entity.*;
import net.minecraft.world.phys.AABB;
import java.util.*;
import static dev.gamebridge.Jsons.*;

/** Read a bounded set of loaded entities. Persistent data is opt-in and read only. */
final class EntitySurvey {
    static JsonObject run(Lab lab,JsonObject a) {
        int limit=integer(a,"limit",1,256,64);
        double range=num(a,"range",.01,512,32);
        var result=new JsonArray();
        int matches=0;
        var list=new ArrayList<Entity>();
        if(a.has("id")) list.add(lab.find(str(a,"id")));
        else if(a.has("uuid")) {
            var e=lab.level.getEntity(UUID.fromString(str(a,"uuid")));
            if(e!=null) list.add(e);
        }else{
            var p=lab.observer.position();
            list.addAll(lab.level.getEntities(lab.observer,new AABB(p,p).inflate(range),e->e.distanceToSqr(p)<=range*range));
            list.sort(Comparator.comparingDouble(e->e.distanceToSqr(p)));
        }
        int bytes=0;
        for(var e:list) {
            if(e.level()!=lab.level || e.isRemoved()) continue;
            if(a.has("uuid") && !e.getStringUUID().equals(str(a,"uuid"))) continue;
            if(a.has("type") && !Lab.type(e).equals(str(a,"type"))) continue;
            if(a.has("tag") && !e.getTags().contains(str(a,"tag"))) continue;
            if(a.has("name") && !e.getName().getString().equals(str(a,"name"))) continue;
            if(++matches>limit) continue;
            var row=lab.describe(e);
            row.addProperty("width",e.getBbWidth());
            row.addProperty("height",e.getBbHeight());
            row.addProperty("distance",Math.sqrt(e.distanceToSqr(lab.observer)));
            if(e instanceof LivingEntity l) row.add("attack",obj("swinging",l.swinging,"swingTime",l.swingTime,
                    "progress",l.getAttackAnim(1),"hurtTime",l.hurtTime,"using",l.isUsingItem(),"useTicks",l.getTicksUsingItem()));
            if(e instanceof Mob m){
                row.addProperty("aggressive",m.isAggressive());
                row.addProperty("targetUUID",m.getTarget()==null?null:m.getTarget().getStringUUID());
            }
            if(a.has("persistent")){
                var arg=a.get("persistent");
                CompoundTag tag=new CompoundTag();
                if(arg.isJsonArray()){
                    for(var element:arg.getAsJsonArray()){
                        String key=element.getAsString();
                        if(e.getPersistentData().contains(key))tag.put(key,e.getPersistentData().get(key));
                    }
                } else if(flag(a,"persistent",false)) tag=e.getPersistentData();
                check(tag.sizeInBytes()<=262144,"Persistent data exceeds 256 KiB; select keys");
                row.add("persistent",NbtOps.INSTANCE.convertTo(JsonOps.INSTANCE,tag));
            }
            if(a.has("saved")){
                check(!(e instanceof net.minecraft.world.entity.player.Player),"Saved NBT queries are for non-player entities");
                var keys=a.getAsJsonArray("saved");
                check(keys.size()>0 && keys.size()<=64,"Select 1..64 root keys for saved NBT");
                var all=e.saveWithoutId(new CompoundTag());
                var tag=new CompoundTag();
                for(var key:keys){
                    String name=key.getAsString();
                    if(all.contains(name)) tag.put(name,all.get(name));
                }
                check(tag.sizeInBytes()<=262144,"Reduce selected save tags");
                row.add("saved",NbtOps.INSTANCE.convertTo(JsonOps.INSTANCE,tag));
            }
            bytes+=row.toString().length();
            check(bytes<=2000000,"Reduce entity limit or select persistent keys");
            result.add(row);
        }
        return obj("entities",result,"count",matches,"truncated",matches>limit,"dimension",Travel.name(lab.level),
                   "scope","loaded","context",lab.context());
    }
}
