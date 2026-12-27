package dev.vfxstudio.client;

import com.lowdragmc.photon.client.fx.*;
import com.lowdragmc.photon.client.gameobject.IFXObject;
import com.lowdragmc.photon.client.gameobject.emitter.particle.ParticleEmitter;
import dev.entitystudio.RigPose;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.resources.ResourceLocation;
import org.joml.Matrix3f;
import org.joml.Quaternionf;
import org.joml.Vector3d;

/** One root per validated cue. The server still owns cast, damage and interruption. */
final class PhotonPlayback implements ClientEffects.Playback, IEffectExecutor {
    private final ClientLevel level;
    private final FXRuntime runtime;
    private final int generation=FXHelper.generation();
    private final ParticleEmitter[] layers;
    private final Quaternionf rotation=new Quaternionf();
    private final Matrix3f basis=new Matrix3f();
    private RigPose.Anchor pose;
    private int simulated;
    private boolean paused;

    static PhotonPlayback start(String effect, ClientLevel level, RigPose.Anchor pose){
        PhotonPlayback play=null;
        try {
            FX fx=FXHelper.getFX(ResourceLocation.parse(effect));
            if(fx==null || fx.getFxData().objects().isEmpty())return null;
            play=new PhotonPlayback(level,fx.createRuntime(),pose);
            play.runtime.emit(play);
            return play;
        }catch(RuntimeException ex){
            if(play!=null)play.stop();
            com.mojang.logging.LogUtils.getLogger().warn("Cannot play Photon asset {}",effect,ex);
            return null;
        }
    }
    private PhotonPlayback(ClientLevel level, FXRuntime runtime, RigPose.Anchor pose) {
        this.level=level;this.runtime=runtime;
        layers=runtime.objects.values().stream().filter(ParticleEmitter.class::isInstance)
            .map(ParticleEmitter.class::cast).toArray(ParticleEmitter[]::new);
        setPose(pose);
    }
    public ClientLevel getLevel(){return level;}
    private void setPose(RigPose.Anchor anchor){
        if(anchor==pose)return;
        pose=anchor;
        var r=pose.right();var u=pose.up();var f=pose.forward();
        basis.set((float)r.x,(float)r.y,(float)r.z,(float)u.x,(float)u.y,(float)u.z,(float)f.x,(float)f.y,(float)f.z);
        rotation.setFromNormalized(basis);
        var p=pose.position();
        runtime.getRoot().setWorldPosition(p.x,p.y,p.z);
        runtime.getRoot().updateRotation(rotation);
    }
    public boolean sampleRootWorldPose(IFXObject root,float t,Vector3d pos,Quaternionf rot) {
        if(root!=runtime.getRoot() || t<0 || t>1)return false;
        var p=pose.position();
        pos.set(p.x,p.y,p.z);
        rot.set(rotation);
        return true;
    }
    public void move(RigPose.Anchor anchor,int age,boolean frozen){
        setPose(anchor);
        // Frozen /tick step can advance the integrated server independently of the particle engine.
        // simulate() steps Photon itself, then leaves the layer paused. Normal play runs on Photon's clock.
        int target=age+1;
        if(simulated==0 || (frozen && (!paused || target>simulated))){
            for(var layer:layers){
                float due=target-layer.getAgeF();
                if(due>0)layer.simulate(due,false);
                else if(frozen)layer.pause();
                if(!frozen && layer.isPlaybackPaused())layer.play();
            }
            simulated=target;
            paused=frozen;
        }
        if(paused&&!frozen){
            for(var layer:layers)if(layer.isPlaybackPaused())layer.play();
            paused=false;
        }
    }
    public int particles(){
        int n=0;
        for(var layer:layers)n+=layer.getParticleAmount();
        return n;
    }
    public boolean invalidated(){return generation!=FXHelper.generation();}
    public void stop(){runtime.destroy(true);}
}
