package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.*;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.enchantment.*;
import net.minecraft.core.registries.*;
import net.minecraft.tags.*;
import static dev.gamebridge.Jsons.*;

/** Read-only taps, enabled only on the server thread of a recording isolated lab. */
public final class DamageProbe {
    private static final ThreadLocal<DamageProbe> ACTIVE=new ThreadLocal<>();
    private final Trace trace;
    private final Deque<Hit> stack=new ArrayDeque<>();
    private final Deque<Calculation> work=new ArrayDeque<>();
    private final Map<DamageSource,Calculation> pending=new IdentityHashMap<>();
    private long serial;
    private record Hit(LivingEntity target,long id,float hp) {}
    private record Calculation(Entity target,long tick,JsonObject data,Deque<Effect> effects) {}
    private record Effect(Enchantment enchantment,JsonObject data) {}
    DamageProbe(Trace trace){this.trace=trace;}
    static void begin(Trace trace){ACTIVE.set(new DamageProbe(trace));}
    static void end(){ACTIVE.remove();}
    static void tag(Entity e,JsonObject data){
        var p=ACTIVE.get();
        if(p!=null && !p.stack.isEmpty() && p.stack.peek().target==e)data.addProperty("attackId",p.stack.peek().id);
    }
    private static JsonObject item(ItemStack stack){
        if(stack==null || stack.isEmpty())return null;
        var levels=obj();
        for(var entry:stack.getEnchantments().entrySet())
            levels.addProperty(entry.getKey().getRegisteredName(),entry.getIntValue());
        return obj("id",BuiltInRegistries.ITEM.getKey(stack.getItem()).toString(),"enchantments",levels);
    }
    public static void calculate(ItemStack stack,Entity target,float base){
        var p=ACTIVE.get();
        if(p==null)return;
        p.work.push(new Calculation(target,target.level().getGameTime(),
            obj("base",base,"weapon",item(stack),"effects",new JsonArray()),new ArrayDeque<>()));
    }
    public static void calculated(DamageSource source,float amount){
        var p=ACTIVE.get();
        if(p==null || p.work.isEmpty())return;
        var calc=p.work.pop();
        calc.data.addProperty("after",amount);
        if(p.pending.size()>256)p.pending.clear();
        p.pending.put(source,calc);
    }
    public static void enchant(Enchantment enchantment,int level,float amount,boolean enter){
        var p=ACTIVE.get();
        if(p==null || p.work.isEmpty())return;
        var calc=p.work.peek();
        if(enter){
            var id=calc.target.registryAccess().registryOrThrow(Registries.ENCHANTMENT).getKey(enchantment);
            var row=obj("id",Objects.toString(id,"unknown"),"level",level,"before",amount,"conditions",new JsonArray());
            calc.effects.push(new Effect(enchantment,row));
            calc.data.getAsJsonArray("effects").add(row);
        } else if(!calc.effects.isEmpty())calc.effects.pop().data.addProperty("after",amount);
    }
    public static void matched(Object effect,boolean passed){
        var p=ACTIVE.get();
        if(p==null || p.work.isEmpty() || p.work.peek().effects.isEmpty())return;
        var current=p.work.peek().effects.peek();
        for(var test:current.enchantment.getEffects(EnchantmentEffectComponents.DAMAGE))
            if(test==effect){current.data.getAsJsonArray("conditions").add(passed);break;}
    }
    public static void enter(LivingEntity e,DamageSource source,float amount,float last){
        var p=ACTIVE.get();
        if(p==null)return;
        var calc=p.pending.remove(source);
        boolean scoped=p.trace.includes(e);
        p.stack.push(new Hit(e,scoped?++p.serial:-1,e.getHealth()));
        if(!scoped)return;
        try {
            var direct=source.getDirectEntity();
            Entity from=source.getEntity();
            JsonObject enchant=calc!=null && calc.target==e && calc.tick==e.level().getGameTime()?calc.data:null;
            var row=obj("kind",source.getMsgId(),"source",p.trace.owner(from),
                "sourceUUID",from==null?null:from.getStringUUID(),"attackerType",from==null?null:Lab.type(from),
                "direct",direct==null?null:Lab.type(direct),"targetType",Lab.type(e),"targetName",e.getName().getString(),
                "amount",amount,"hp",e.getHealth(),"absorption",e.getAbsorptionAmount(),"armor",e.getArmorValue(),
                "blocking",e.isBlocking(),"invulnerableTicks",e.invulnerableTime,"lastHurt",last,
                "bypassCooldown",source.is(DamageTypeTags.BYPASSES_COOLDOWN),"bypassArmor",source.is(DamageTypeTags.BYPASSES_ARMOR),
                "wet",e.isInWaterOrRain(),"inWater",e.isInWater(),
                "sensitiveToImpaling",e.getType().is(EntityTypeTags.SENSITIVE_TO_IMPALING),
                "effects",e.getActiveEffects().stream().map(Object::toString).toList(),
                "weapon",enchant==null?item(source.getWeaponItem()):enchant.get("weapon"),"enchantment",enchant);
            p.trace.record("attack.begin",e,row);
        } catch(RuntimeException ex){
            p.trace.record("attack.begin",e,obj("amount",amount,"unavailable",ex.getClass().getSimpleName()));
        }
    }
    public static void exit(LivingEntity e,boolean accepted){
        var p=ACTIVE.get();
        if(p==null || p.stack.isEmpty() || p.stack.peek().target!=e)return;
        var hit=p.stack.peek();
        if(hit.id>=0)p.trace.record("attack.end",e,obj("accepted",accepted,"hp",e.getHealth(),"netLost",hit.hp-e.getHealth(),
            "absorption",e.getAbsorptionAmount(),"alive",e.isAlive()));
        p.stack.pop();
    }
}
