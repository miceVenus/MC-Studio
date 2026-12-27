package dev.entitystudio.client;

import com.mojang.blaze3d.vertex.*;
import dev.entitystudio.Definition;
import java.util.*;
import net.minecraft.client.model.geom.ModelPart;
import net.minecraft.core.Direction;

/** Per-LOD geometry. The emission pass only traverses the ancestors of visible emissive faces. */
final class RenderMesh {
    private static final Direction[] DIRECTIONS={Direction.DOWN,Direction.UP,Direction.WEST,
            Direction.NORTH,Direction.EAST,Direction.SOUTH};
    private final Map<String,ModelPart> parts=new LinkedHashMap<>();
    private final Map<String,ModelPart> roots=new LinkedHashMap<>();

    RenderMesh(Definition def,int tier,boolean glow,boolean separate) {
        var cubes=new HashMap<String,List<ModelPart.Cube>>();
        var bones=new LinkedHashMap<String,Definition.Bone>();
        for(var b:def.bones())bones.put(b.name(),b);
        if(def.visual()==null) {
            for(var b:def.bones())for(var box:b.boxes())
                add(cubes,b.name(),box,box.center(),63,def.atlas());
        } else for(var p:def.visual().pieces()) {
            int mask=p.faces()[tier] & (glow?p.glow():63);
            if(mask==0)continue;
            var box=bones.get(p.source()).boxes()[p.index()];
            add(cubes,separate?p.source():p.bone(),box,separate?box.center():p.center(),mask,def.atlas());
        }
        var children=new HashMap<String,Map<String,ModelPart>>();
        var needed=new HashSet<String>();
        for(String key:cubes.keySet())
            for(String n=key;n!=null && needed.add(n);n=bones.get(n).parent()){}
        for(var b:def.bones()) if(needed.contains(b.name())) {
            var kids=new LinkedHashMap<String,ModelPart>();
            children.put(b.name(),kids);
            var part=new ModelPart(cubes.getOrDefault(b.name(),List.of()),kids);
            parts.put(b.name(),part);
            (b.parent()==null?roots:children.get(b.parent())).put(b.name(),part);
        }
    }
    private static void add(Map<String,List<ModelPart.Cube>> cubes,String bone,Definition.Box b,float[] c,int mask,int atlas) {
        var dirs=EnumSet.noneOf(Direction.class);
        for(int i=0;i<6;i++)if((mask & (1<<i))!=0)dirs.add(DIRECTIONS[i]);
        var sz=b.size();var uv=b.uvSize();
        float x=uv==null?sz[0]:uv[0],y=uv==null?sz[1]:uv[1],z=uv==null?sz[2]:uv[2];
        var cube=new ModelPart.Cube(b.uv()[0],b.uv()[1],c[0]-x*.5f,-c[1]-y*.5f,-c[2]-z*.5f,
            x,y,z,(sz[0]-x)*.5f,(sz[1]-y)*.5f,(sz[2]-z)*.5f,false,atlas,atlas,dirs);
        cubes.computeIfAbsent(bone,k->new ArrayList<>()).add(cube);
    }
    boolean empty(){return roots.isEmpty();}
    void render(Map<String,ModelPart> pose,PoseStack stack,VertexConsumer out,int light,int overlay,int color) {
        parts.forEach((name,part)->{
            var source=pose.get(name);
            part.copyFrom(source);
            part.visible=source.visible;
        });
        for(var part:roots.values())part.render(stack,out,light,overlay,color);
    }
}
