package dev.entitystudio;

import java.util.UUID;
import net.neoforged.bus.api.Event;

/** Stop presentation for this identity. Unload preserves the active server action for a later load. */
public final class StudioInterruptEvent extends Event {
    private final UUID entityUUID;
    private final String entity,revision,clip,reason,dimension;
    private final int cast,tick,stage;
    private final long gameTime;
    private final float poseTick;

    StudioInterruptEvent(StudioMob mob,String reason) {
        this.entityUUID=mob.getUUID();
        this.entity=mob.def.id();
        this.revision=mob.def.revision();
        this.clip=mob.animationClip();
        this.cast=mob.casts;
        this.stage=mob.castStage();
        this.tick=mob.frame();
        this.poseTick=mob.animationTime(0);
        this.gameTime=mob.level().getGameTime();
        this.dimension=mob.level().dimension().location().toString();
        this.reason=reason;
    }
    public UUID entityUUID(){return entityUUID;}
    public String entity(){return entity;}
    public String revision(){return revision;}
    public String clip(){return clip;}
    public int cast(){return cast;}
    public int stage(){return stage;}
    public int tick(){return tick;}
    public float poseTick(){return poseTick;}
    public long gameTime(){return gameTime;}
    public String dimension(){return dimension;}
    public String reason(){return reason;}
}
