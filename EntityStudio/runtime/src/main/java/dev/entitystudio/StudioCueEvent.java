package dev.entitystudio;

import net.neoforged.bus.api.Event;

/**
 * Server-thread notification on NeoForge.EVENT_BUS. One notification per cue per cast.
 * Subscribers can send their own visual packet. Never apply damage from a client signal.
 */
public final class StudioCueEvent extends Event {
    private final StudioMob mob;
    private final Definition.Cue cue;
    private final int cast, tick;
    private final String clip;
    private final RigPose.Anchor anchor;
    private final long gameTime;
    private final int stage;
    private final String dimension;
    private final java.util.UUID entityUUID;
    StudioCueEvent(StudioMob mob, Definition.Cue cue, RigPose.Anchor anchor) {
        this.mob=mob;
        this.cue=new Definition.Cue(cue.id(),cue.track(),cue.action(),cue.tick(),cue.socket(),
                cue.volume(),cue.payload()==null?null:cue.payload().deepCopy());
        this.cast=mob.casts;
        this.clip=mob.animationClip();
        this.tick=mob.frame();
        this.anchor=anchor;
        this.gameTime=mob.level().getGameTime();
        this.stage=mob.castStage();
        this.dimension=mob.level().dimension().location().toString();
        this.entityUUID=mob.getUUID();
    }
    public StudioMob mob(){return mob;}
    public Definition.Cue cue(){return cue;}
    public int cast(){return cast;}
    public String clip(){return clip;}
    public int tick(){return tick;}
    public RigPose.Anchor anchor(){return anchor;}
    public long gameTime(){return gameTime;}
    public int stage(){return stage;}
    public int sourceTick(){return cue.tick();}
    public String dimension(){return dimension;}
    public java.util.UUID entityUUID(){return entityUUID;}
    public String revision(){return mob.def.revision();}
}
