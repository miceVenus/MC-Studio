package dev.gamebridge.mixin;

import dev.gamebridge.DamageProbe;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.enchantment.*;
import net.minecraft.world.level.storage.loot.LootContext;
import org.apache.commons.lang3.mutable.MutableFloat;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.*;

@Mixin(EnchantmentHelper.class)
abstract class EnchantTap {
    @Inject(method="modifyDamage",at=@At("HEAD"))
    private static void gamebridge$before(ServerLevel level,ItemStack item,Entity target,DamageSource source,float amount,CallbackInfoReturnable<Float> result){
        DamageProbe.calculate(item,target,amount);
    }
    @Inject(method="modifyDamage",at=@At("RETURN"))
    private static void gamebridge$after(ServerLevel level,ItemStack item,Entity target,DamageSource source,float amount,CallbackInfoReturnable<Float> result){
        DamageProbe.calculated(source,result.getReturnValueF());
    }
}

@Mixin(Enchantment.class)
abstract class EffectTap {
    @Inject(method="modifyDamage",at=@At("HEAD"))
    private void gamebridge$before(ServerLevel level,int rank,ItemStack item,Entity target,DamageSource source,MutableFloat amount,CallbackInfo result){
        DamageProbe.enchant((Enchantment)(Object)this,rank,amount.floatValue(),true);
    }
    @Inject(method="modifyDamage",at=@At("RETURN"))
    private void gamebridge$after(ServerLevel level,int rank,ItemStack item,Entity target,DamageSource source,MutableFloat amount,CallbackInfo result){
        DamageProbe.enchant((Enchantment)(Object)this,rank,amount.floatValue(),false);
    }
}

@Mixin(ConditionalEffect.class)
abstract class ConditionTap {
    @Inject(method="matches",at=@At("RETURN"))
    private void gamebridge$result(LootContext context,CallbackInfoReturnable<Boolean> result){
        DamageProbe.matched(this,result.getReturnValueZ());
    }
}
