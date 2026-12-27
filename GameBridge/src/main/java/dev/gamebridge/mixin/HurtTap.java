package dev.gamebridge.mixin;

import dev.gamebridge.DamageProbe;
import net.minecraft.world.damagesource.DamageSource;
import net.minecraft.world.entity.LivingEntity;
import org.spongepowered.asm.mixin.*;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(LivingEntity.class)
abstract class HurtTap {
    @Shadow protected float lastHurt;
    @Inject(method="hurt",at=@At("HEAD"))
    private void gamebridge$begin(DamageSource source,float amount,CallbackInfoReturnable<Boolean> result){
        DamageProbe.enter((LivingEntity)(Object)this,source,amount,lastHurt);
    }
    @Inject(method="hurt",at=@At("RETURN"))
    private void gamebridge$end(DamageSource source,float amount,CallbackInfoReturnable<Boolean> result){
        DamageProbe.exit((LivingEntity)(Object)this,result.getReturnValueZ());
    }
}
