package dev.vfxstudio;

import dev.entitystudio.*;
import java.util.*;
import net.minecraft.world.phys.Vec3;
import net.minecraft.network.RegistryFriendlyByteBuf;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.minecraft.resources.ResourceLocation;

/** Only immutable presentation values travel from server to client. */
public record Signal(String session, String dimension, String entity, UUID entityUUID, int networkId,
                     int cast, String clip, int stage, String cueId, String signal, String socket,
                     String effect, String revision, int tick, int sourceTick, long gameTime, int hit,
                     double[] position, double[][] axes, double[] aim, String volume, double radius,
                     List<double[]> path, String reason, String source) implements CustomPacketPayload {
    public static final Type<Signal> TYPE=new Type<>(ResourceLocation.fromNamespaceAndPath(VfxStudio.ID,"signal"));
    public static final StreamCodec<RegistryFriendlyByteBuf,Signal> CODEC=StreamCodec.of(
        (buf, packet)->buf.writeUtf(ReefPack.JSON.toJson(packet),32767),
        buf->ReefPack.JSON.fromJson(buf.readUtf(32767),Signal.class)
    );
    @Override public Type<Signal> type() {return TYPE;}
    public static double[] xyz(Vec3 p){return new double[]{p.x,p.y,p.z};}
    public static double[][] axes(RigPose.Anchor a){return new double[][]{xyz(a.right()),xyz(a.up()),xyz(a.forward())};}
    public static Vec3 vector(double[] p){return new Vec3(p[0],p[1],p[2]);}
    public RigPose.Anchor anchor(){return new RigPose.Anchor(vector(position),vector(axes[0]),vector(axes[1]),vector(axes[2]));}
    public String castKey(){return String.join("|",session,dimension,source,entityUUID.toString(),Integer.toString(cast),clip);}
    public String instanceId(){return castKey()+"|"+cueId;}
    public static Signal from(StudioCueEvent e,ReefPack.Binding b) {
        StudioMob mob=e.mob();
        var a=Objects.equals(b.socket(),e.cue().socket())?e.anchor()
            :mob.poseAt(e.clip(),mob.animationTime(0)).socket(b.socket());
        List<double[]> path=List.of();
        String volume="";
        double radius=mob.radius();
        if(e.cue().action().equals("reef/warn")){
            var region=mob.impactRegion().orElse(null);
            var damage=mob.def.combat(e.clip(),"damage");
            if(damage!=null&&damage.volume()!=null)volume=damage.volume();
            if(region!=null){
                radius=region.spec().radius()/16.0;
                path=region.path().stream().map(Signal::xyz).toList();
            }
        }
        return new Signal(VfxStudio.session(),e.dimension(),mob.def.id(),e.entityUUID(),mob.getId(),
                e.cast(),e.clip(),e.stage(),e.cue().id(),e.cue().action(),b.socket(),b.effect(),VfxStudio.PACK.revision(),
                e.tick(),e.sourceTick(),e.gameTime(),mob.hit(),xyz(a.position()),axes(a),xyz(mob.center()),volume,radius,path,"","combat");
    }
    public Signal interruption(StudioInterruptEvent e) {
        return new Signal(session,dimension,entity,entityUUID,networkId,cast,clip,stage,"interrupt","cancel","$root","",revision,
                e.tick(),Math.round(e.poseTick()),e.gameTime(),hit,position,axes,aim,"",0,List.of(),e.reason(),source);
    }
    public static Signal preview(UUID observer, String dimension, String effect, int token, long time, Vec3 pos) {
        return new Signal(VfxStudio.session(),dimension,"vfxstudio:preview",observer,-1,token,"preview",1,"test","preview","$root",
                effect,VfxStudio.PACK.revision(),0,0,time,0,xyz(pos),new double[][]{{1,0,0},{0,1,0},{0,0,1}},xyz(pos),"",0,List.of(),"","preview");
    }
}
