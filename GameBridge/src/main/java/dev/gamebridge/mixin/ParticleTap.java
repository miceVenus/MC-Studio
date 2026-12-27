package dev.gamebridge.mixin;

import dev.gamebridge.Telemetry;
import dev.gamebridge.FrameBench;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import net.minecraft.client.particle.Particle;
import net.minecraft.client.particle.ParticleEngine;
import net.minecraft.core.particles.ParticleOptions;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(ParticleEngine.class)
abstract class ParticleTap {
    @Inject(method="render(Lnet/minecraft/client/renderer/LightTexture;Lnet/minecraft/client/Camera;FLnet/minecraft/client/renderer/culling/Frustum;Ljava/util/function/Predicate;)V",at=@At("HEAD"),cancellable=true)
    private void gamebridge$benchmarkParticles(CallbackInfo info){
        if(FrameBench.hideParticles())info.cancel();
    }
    @Inject(method="createParticle", at=@At("RETURN"))
    private void gamebridge$created(ParticleOptions option,double x,double y,double z,double dx,double dy,double dz,
                                    CallbackInfoReturnable<Particle> result) {
        if(result.getReturnValue()!=null) Telemetry.particle(option,x,y,z);
    }
}
