package dev.gamebridge;

import com.google.gson.JsonObject;
import java.nio.file.*;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.*;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.*;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.Property;
import net.minecraft.world.level.levelgen.structure.templatesystem.*;
import static dev.gamebridge.Jsons.*;

final class Arena {
    static BlockPos base(){return BlockPos.containing(ORIGIN);}
    private static final int R=22, TOP=16;
    private final Lab lab;
    private final ServerLevel level;
    private final Map<String,Map<BlockPos,BlockState>> snapshots=new HashMap<>();
    Arena(Lab lab) {this.lab=lab;level=lab.level;}

    void loadChunks() {
        var b=base();
        for (int x=(b.getX()-R)>>4;x<=(b.getX()+R)>>4;x++)
            for (int z=(b.getZ()-R)>>4;z<=(b.getZ()+R)>>4;z++) level.getChunk(x,z);
    }
    private void place(int x,int y,int z,Block block) {
        BlockPos p=base().offset(x,y,z);
        if (level.getBlockState(p)!=block.defaultBlockState()) level.setBlock(p,block.defaultBlockState(),Block.UPDATE_CLIENTS);
    }
    void reset(String style) {
        var BASE=base();
        for (var p:BlockPos.betweenClosed(BASE.offset(-R,-3,-R),BASE.offset(R,TOP,R))) {
            if (!level.isEmptyBlock(p)) level.setBlock(p,Blocks.AIR.defaultBlockState(),Block.UPDATE_CLIENTS);
        }
        for (int x=-R;x<=R;x++) for (int z=-R;z<=R;z++) {
            if (style.equals("flat")) {
                place(x,-1,z,Blocks.SMOOTH_STONE);
                continue;
            }
            // A dry octagonal platform. The low outer blue ring is solid so tests are independent of fluid ticks.
            int q=Math.max(Math.abs(x),Math.abs(z));
            int edge=Math.max(q*2,Math.abs(x)+Math.abs(z)+4);
            int seed=Math.floorMod(213*x+76*z+x*z*161,61);
            if (edge<=20) {
                Block tile=edge==20?Blocks.DARK_PRISMARINE:edge==18?Blocks.PRISMARINE_BRICKS:
                    seed<7?Blocks.SMOOTH_SANDSTONE:seed<36?Blocks.SANDSTONE:Blocks.CUT_SANDSTONE;
                if (edge>=18 && edge<=20 && (x==0 || z==0 || Math.abs(x)==Math.abs(z))) tile=Blocks.SEA_LANTERN;
                place(x,-1,z,tile);
            } else {
                place(x,-2,z,seed<5?Blocks.CYAN_STAINED_GLASS:seed<14?Blocks.LIGHT_BLUE_TERRACOTTA:Blocks.CYAN_CONCRETE);
                place(x,-3,z,Blocks.PRISMARINE_BRICKS);
                if (seed<7 && q>12) {
                    int high=(seed*11+x*x+z*z)%4;
                    for(int y=-1;y<high;y++) place(x,y,z,y==high-1?Blocks.PRISMARINE:Blocks.DARK_PRISMARINE);
                    place(x,high,z,seed%2==1?Blocks.OXIDIZED_COPPER:Blocks.SEA_LANTERN);
                }
            }
        }
        if (style.equals("reef")) {
            for(int[] spot:new int[][]{{-8,-8},{8,-8},{-8,8},{8,8},{0,-10},{0,10},{10,0},{-10,0}}) {
                int x=spot[0],z=spot[1];
                place(x,0,z,Blocks.DARK_PRISMARINE);
                place(x,1,z,Blocks.CHISELED_SANDSTONE);
                place(x,2,z,Blocks.SEA_LANTERN);
                place(x,3,z,Blocks.OXIDIZED_CUT_COPPER_SLAB);
            }
        }
    }

    static BlockPos at(JsonObject a,String field) {
        var pos=xyz(a,field,R);
        check(pos.x==Math.floor(pos.x) && pos.y==Math.floor(pos.y) && pos.z==Math.floor(pos.z) &&
                pos.y>=-3 && pos.y<=TOP,"Use integer arena coordinates, y within -3..16");
        return base().offset((int)pos.x,(int)pos.y,(int)pos.z);
    }
    private static <T extends Comparable<T>> BlockState set(BlockState state,Property<T> field,String value) {
        return state.setValue(field,field.getValue(value).orElseThrow(()->
                new IllegalArgumentException("Unknown value "+field.getName()+"="+value)));
    }
    JsonObject command(String op,JsonObject args) throws Exception {
        if (op.equals("block")) {
            var p=at(args,"pos");
            if (args.has("type")) {
                var block=BuiltInRegistries.BLOCK.getOptional(ResourceLocation.parse(str(args,"type"))).orElseThrow();
                var value=block.defaultBlockState();
                if (args.has("properties")) for (var attr:args.getAsJsonObject("properties").entrySet()) {
                    var property=block.getStateDefinition().getProperty(attr.getKey());
                    check(property!=null,"Unknown block property "+attr.getKey());
                    value=set(value,property,attr.getValue().getAsString());
                }
                level.setBlockAndUpdate(p,value);
                lab.trace.record("block",null,args);
            }
            var state=level.getBlockState(p);
            var properties=new JsonObject();
            state.getValues().forEach((field,value)->properties.addProperty(field.getName(),value.toString()));
            return obj("type",BuiltInRegistries.BLOCK.getKey(state.getBlock()).toString(),"state",state.toString(),
                    "properties",properties);
        }
        String action=str(args,"action"),name=label(args,"name");
        if (action.equals("paste")) {
            var p=at(args,"pos");
            Path file=lab.bridge.io.resolve(name+".nbt");
            var checked=CheckedTemplate.read(file,level,args,2_097_152);
            var template=checked.template();
            var size=template.getSize();
            var BASE=base();
            var hi=p.offset(size.getX()-1,size.getY()-1,size.getZ()-1).subtract(BASE);
            check(size.getX()>=1 && size.getY()>=1 && size.getZ()>=1 && size.getX()<=45 && size.getZ()<=45 &&
                    size.getY()<=20 && hi.getX()<=R && hi.getZ()<=R && hi.getY()<=TOP,"Structure outside arena");
            var settings=new StructurePlaceSettings().setIgnoreEntities(true);
            check(template.placeInWorld(level,p,p,settings,level.random,Block.UPDATE_CLIENTS),"Structure failed to place");
            var receipt=obj("placed",name,"instanceId",UUID.randomUUID().toString(),"size",checked.size(),
                "origin",CheckedTemplate.point(p.subtract(BASE)),"worldOrigin",CheckedTemplate.point(p),
                "dimension",level.dimension().location().toString(),"sha256",checked.sha256(),
                "revision",opt(args,"revision",checked.sha256()),"structureId",opt(args,"structureId",name),
                "markerSha256",args.get("markerSha256"),"blockEntities",checked.blockEntities(),
                "entities","ignored","space","arena");
            lab.trace.record("structure.placed",null,receipt.deepCopy());
            receipt.add("context",lab.context());
            return receipt;
        }
        if (action.equals("capture")) {
            check(snapshots.size()<12 || snapshots.containsKey(name),"Snapshot limit");
            var data=new HashMap<BlockPos,BlockState>();
            for (var p:BlockPos.betweenClosed(at(args,"from"),at(args,"to"))) {
                check(!level.getBlockState(p).hasBlockEntity(),"Snapshot supports plain blocks only");
                data.put(p.immutable(),level.getBlockState(p));
            }
            snapshots.put(name,data);
            return obj("blocks",data.size());
        }
        check(action.equals("restore") && snapshots.containsKey(name),"Unknown snapshot");
        snapshots.get(name).forEach((p,s)->level.setBlock(p,s,Block.UPDATE_CLIENTS));
        return obj("restored",snapshots.get(name).size());
    }
}
