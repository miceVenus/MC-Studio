package dev.vfxstudio.flow;

import net.neoforged.api.distmarker.Dist;
import net.neoforged.fml.common.Mod;

/** A client-only visual. No networking, world writes or diagnostic endpoints. */
@Mod(value="vfxstudio_flow", dist=Dist.CLIENT)
public final class LivingCurrents {
    public LivingCurrents() { FlowRenderer.install(Catalog.load()); }
}
