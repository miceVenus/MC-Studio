package dev.vfxbench;

import com.google.gson.*;
import com.lowdragmc.photon.client.fx.*;
import com.lowdragmc.photon.gui.editor.FXProject;
import com.lowdragmc.photon.client.gameobject.emitter.particle.ParticleEmitter;
import com.lowdragmc.photon.client.gameobject.emitter.data.EmissionSetting;
import com.lowdragmc.photon.client.gameobject.emitter.data.shape.*;
import java.io.IOException;
import java.nio.file.*;
import net.minecraft.client.Minecraft;
import net.minecraft.nbt.*;

final class NativeCheck {
    static JsonObject run(JsonObject args,Minecraft mc){
        var out=new JsonObject();
        var registry=mc.level.registryAccess();
        var base=mc.gameDirectory.toPath().resolve("vfxbench");
        try {
            Files.createDirectories(base);
            var project=new FXProject();
            if(args.get("action").getAsString().equals("schema")){
                for(var shape:new IShape[]{new Circle(),new Sphere(),new Cone()}){
                    var emitter=new ParticleEmitter();
                    emitter.setName(shape.getClass().getSimpleName());
                    var c=emitter.config;
                    c.shape.setShape(shape);
                    c.emission.getBursts().add(new EmissionSetting.Burst());
                    c.colorOverLifetime.setEnable(true);
                    c.velocityOverLifetime.setEnable(true);
                    c.sizeOverLifetime.setEnable(true);
                    c.setLooping(false);
                    c.setAutoRandomSeed(false);
                    project.getFx().getFxData().objects().add(emitter);
                }
                NbtIo.writeCompressed(project.serializeNBT(registry),base.resolve("sample.fxproj"));
            } else {
                var path=base.resolve("input.fxproj");
                project.deserializeNBT(registry,NbtIo.readCompressed(path,NbtAccounter.create(16777216)));
            }
            var fx=project.getFx();
            var tag=fx.serializeNBT(registry);
            tag.putInt("version",FXProject.VERSION);
            NbtIo.writeCompressed(tag,base.resolve("output.fx"));
            var names=new JsonArray();
            for(var object:fx.getFxData().objects())names.add(object.getName());
            out.add("objects",names);
            out.addProperty("version",FXProject.VERSION);
            return out;
        }catch(IOException e){throw new IllegalArgumentException(e);}
    }
}
