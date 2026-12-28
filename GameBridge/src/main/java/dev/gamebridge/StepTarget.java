package dev.gamebridge;

import com.google.gson.*;
import com.mojang.brigadier.StringReader;
import java.util.*;
import net.minecraft.commands.arguments.blocks.BlockStateParser;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import static dev.gamebridge.Jsons.*;

/** Parse stop conditions once. Event matching never polls the client or loads chunks. */
final class StepTarget {
    private static final Set<String> EVENTS=Set.of("event","actor","uuid","dimension","type","data");
    private static final Set<String> NUMERIC=Set.of("gameTime","dayTime","tick","elapsedTicks",
            "health","healthRatio","entityCount");
    private final JsonObject spec;
    final String event,field;
    private final String comparison;
    private final BlockPos pos;
    private final JsonElement expected;

    static List<StepTarget> parse(JsonElement input) throws Exception {
        if(input==null) return List.of();
        var items=new JsonArray();
        if(input.isJsonArray()) items=input.getAsJsonArray();
        else items.add(input);
        check(!items.isEmpty() && items.size()<=64,"Expected 1..64 stop conditions");
        var targets=new ArrayList<StepTarget>();
        for(var item:items) targets.add(new StepTarget(item));
        return targets;
    }
    private StepTarget(JsonElement item) throws Exception {
        spec=item.isJsonObject()?item.getAsJsonObject():obj("event",item);
        if(spec.has("dimension")) ResourceLocation.parse(str(spec,"dimension"));
        if(spec.has("actor")) label(spec,"actor");
        if(spec.has("uuid")) UUID.fromString(str(spec,"uuid"));
        if(spec.has("type")) ResourceLocation.parse(str(spec,"type"));
        if(spec.has("event")){
            check(EVENTS.containsAll(spec.keySet()),"Unknown event filter");
            var name=str(spec,"event");
            check(name.matches("[A-Za-z0-9_.-]{1,80}"),"Invalid event name");
            event=switch(name){case "entity.death"->"death"; case "entity.join"->"join"; default->name;};
            check(!spec.has("data") || spec.get("data").isJsonObject(),"data must be a mapping");
            field=null; comparison=null; expected=null; pos=null;
            return;
        }
        event=null;
        field=str(spec,"field");
        comparison=opt(spec,"compare","eq");
        var keys=new HashSet<>(List.of("field","value","compare","dimension"));
        if(field.equals("health") || field.equals("healthRatio") || field.equals("alive")){
            keys.add("actor"); keys.add("uuid");
            check(spec.has("actor")!=spec.has("uuid"),"Choose an actor or UUID");
        }
        if(field.equals("entityCount")){
            keys.add("type");
            check(BuiltInRegistries.ENTITY_TYPE.containsKey(ResourceLocation.parse(str(spec,"type"))),
                    "Unknown entityCount type");
        }
        if(field.equals("block")) keys.add("pos");
        check(keys.containsAll(spec.keySet()),"Unexpected condition argument");
        check(Set.of("eq","ne").contains(comparison) ||
                NUMERIC.contains(field) && Set.of("ge","gt","le","lt").contains(comparison),
                "Invalid comparison for "+field);
        if(field.equals("block")){
            pos=CheckedTemplate.vector(spec,"pos",30000000);
            var input=new StringReader(str(spec,"value"));
            var value=BlockStateParser.parseForBlock(BuiltInRegistries.BLOCK.asLookup(),input,false);
            check(!input.canRead(),"Invalid block condition");
            expected=new JsonPrimitive(BlockStateParser.serialize(value.blockState()));
        } else {
            pos=null;
            expected=spec.get("value");
            check(expected!=null && expected.isJsonPrimitive(),"Expected condition value");
            if(NUMERIC.contains(field)) bounded(expected,-Double.MAX_VALUE,Double.MAX_VALUE,"value");
            else if(field.equals("alive")) flag(spec,"value",false);
            else check(field.equals("weather") && Set.of("rain","clear","thunder").contains(str(spec,"value")),
                    "Unsupported step condition "+field);
        }
    }

    boolean watches(Entity subject){
        if(event==null) return false;
        return (!spec.has("type") || str(spec,"type").equals(Lab.type(subject))) &&
               (!spec.has("uuid") || str(spec,"uuid").equalsIgnoreCase(subject.getStringUUID()));
    }

    boolean matches(JsonObject row,Entity subject){
        if(event==null || !(event.equals(str(row,"event")) || spec.get("event").equals(row.get("event")))) return false;
        for(String key:List.of("actor","dimension","uuid")){
            if(spec.has(key) && !spec.get(key).equals(row.get(key))) return false;
        }
        if(spec.has("type") && (subject==null || !str(spec,"type").equals(Lab.type(subject)))) return false;
        if(spec.has("data")){
            var data=row.getAsJsonObject("data");
            for(var pair:spec.getAsJsonObject("data").entrySet())
                if(!pair.getValue().equals(data.get(pair.getKey()))) return false;
        }
        return true;
    }

    JsonObject evaluate(Lab lab,int executed){
        if(field==null) return null;
        var level=lab.level;
        var dimension=Travel.name(level);
        if(spec.has("dimension") && !str(spec,"dimension").equals(dimension)) return null;
        JsonPrimitive actual=switch(field){
            case "elapsedTicks" -> new JsonPrimitive(executed);
            case "tick" -> new JsonPrimitive(lab.time());
            case "gameTime" -> new JsonPrimitive(level.getGameTime());
            case "dayTime" -> new JsonPrimitive(Math.floorMod(level.getDayTime(),24000));
            case "weather" -> new JsonPrimitive(level.isThundering()?"thunder":level.isRaining()?"rain":"clear");
            case "block" -> {
                var chunk=level.getChunkSource().getChunkNow(pos.getX()>>4,pos.getZ()>>4);
                check(chunk!=null && level.isInWorldBounds(pos),"Condition block not loaded at "+pos);
                yield new JsonPrimitive(BlockStateParser.serialize(chunk.getBlockState(pos)));
            }
            case "entityCount" -> {
                int n=0;
                String type=str(spec,"type");
                for(var entity:level.getAllEntities())
                    if(entity.isAlive() && type.equals(Lab.type(entity))) n++;
                yield new JsonPrimitive(n);
            }
            default -> {
                var e=spec.has("actor")?lab.find(str(spec,"actor")):level.getEntity(UUID.fromString(str(spec,"uuid")));
                check(e instanceof LivingEntity,"Expected a loaded living entity, got "+spec);
                var living=(LivingEntity)e;
                if(field.equals("alive")) yield new JsonPrimitive(living.isAlive());
                yield new JsonPrimitive(field.equals("health")?living.getHealth():living.getHealth()/living.getMaxHealth());
            }
        };
        boolean met;
        if(NUMERIC.contains(field)){
            double value=actual.getAsDouble(),limit=expected.getAsDouble();
            met=switch(comparison){
                case "eq" -> value==limit;
                case "ne" -> value!=limit;
                case "lt" -> value<limit;
                case "le" -> value<=limit;
                case "gt" -> value>limit;
                default -> value>=limit;
            };
        } else met=expected.equals(actual)==comparison.equals("eq");
        if(!met) return null;
        return obj("field",field,"actual",actual,"condition",spec,"dimension",dimension,"gameTime",level.getGameTime());
    }
}
