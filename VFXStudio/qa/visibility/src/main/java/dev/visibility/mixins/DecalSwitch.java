package dev.visibility.mixins;
import com.mojang.blaze3d.vertex.PoseStack;
import dev.entitystudio.StudioMob;
import dev.entitystudio.client.StudioRenderer;
import dev.visibility.Visibility;
import net.minecraft.client.renderer.MultiBufferSource;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.*;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

/** QA negative control. The original renderer has already submitted the actor and reported its pose. */
@Mixin(value=StudioRenderer.class,remap=false)
abstract class DecalSwitch {
    @Inject(method="render(Ldev/entitystudio/StudioMob;FFLcom/mojang/blaze3d/vertex/PoseStack;Lnet/minecraft/client/renderer/MultiBufferSource;I)V",
        at=@At(value="INVOKE",target="Ldev/entitystudio/StudioMob;noteDraw(FZ)V",shift=At.Shift.AFTER),cancellable=true,remap=false)
    private void visibility$control(StudioMob mob,float yaw,float partial,PoseStack stack,MultiBufferSource buffers,int light,CallbackInfo ci){
        if(Visibility.hidden==mob.getId()){Visibility.skipped++;ci.cancel();}
    }
}
