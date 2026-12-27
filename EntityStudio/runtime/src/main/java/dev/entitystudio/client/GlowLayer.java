package dev.entitystudio.client;

import com.mojang.blaze3d.vertex.PoseStack;
import net.minecraft.client.renderer.*;
import net.minecraft.client.renderer.entity.RenderLayerParent;
import net.minecraft.client.renderer.entity.layers.RenderLayer;
import net.minecraft.client.renderer.texture.OverlayTexture;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.entity.LivingEntity;

final class GlowLayer<T extends LivingEntity> extends RenderLayer<T,StudioModel<T>> {
    private final RenderType type;
    GlowLayer(RenderLayerParent<T,StudioModel<T>> parent,ResourceLocation texture) {
        super(parent);type=RenderType.eyes(texture);
    }
    @Override public void render(PoseStack stack,MultiBufferSource source,int light,T entity,float walk,
                                 float pace,float partial,float age,float yaw,float pitch) {
        var model=getParentModel();
        if(model.hasGlow())model.glow(stack,source.getBuffer(type),15728640,OverlayTexture.NO_OVERLAY);
    }
}
