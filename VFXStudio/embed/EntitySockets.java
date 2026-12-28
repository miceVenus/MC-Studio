package studio.embed;

import dev.entitystudio.StudioMob;
import net.minecraft.client.Minecraft;

/** Resolve the current EntityStudio timeline's socket by cue id. Use client-side tracked entities. */
public final class EntitySockets {
    private EntitySockets(){}
    public static VfxPlayer.Follow follow(StudioMob mob,String cueId){
        String animation=mob.animationClip();
        var cue=mob.def.cues(animation).stream().filter(c->c.id().equals(cueId)).findFirst()
                .orElseThrow(()->new IllegalArgumentException("Unknown cue "+animation+"/"+cueId));
        String fallback=cue.socket()==null?"$root":cue.socket();
        return partial->{
            if(!mob.isAlive()||mob.isRemoved()||mob.level()!=Minecraft.getInstance().level||
                    !animation.equals(mob.animationClip())||mob.frame()<0)return null;
            var pose=mob.pose(partial);
            return name->{
                String socket=!name.equals("root")&&mob.def.sockets().containsKey(name)?name:fallback;
                var a=pose.socket(socket);
                return new VfxPlayer.Pose(a.position(),a.right(),a.up(),a.forward());
            };
        };
    }
    public static boolean play(VfxPlayer player,Object id,Object cast,StudioMob mob,String cueId,long start,int ticks){
        return play(player,player.clip.id,id,cast,mob,cueId,start,ticks);
    }
    public static boolean play(VfxPlayer player,String name,Object id,Object cast,StudioMob mob,String cueId,long start,int ticks){
        return player.play(name,id,cast,follow(mob,cueId),start,player.timing(name,ticks));
    }
    /** Map the source cue to the remaining time until the entity's authoritative hit tick. */
    public static boolean untilHit(VfxPlayer player,Object id,Object cast,StudioMob mob,String cueId,long start){
        return untilHit(player,player.clip.id,id,cast,mob,cueId,start);
    }
    public static boolean untilHit(VfxPlayer player,String name,Object id,Object cast,StudioMob mob,String cueId,long start){
        long duration=mob.hit()-mob.frame()+(player.gameTime()-start);
        if(duration<=0||duration>Integer.MAX_VALUE)return false;
        return play(player,name,id,cast,mob,cueId,start,(int)duration);
    }
}
