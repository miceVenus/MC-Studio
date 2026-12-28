package dev.gamebridge;

import com.google.gson.*;
import java.io.ByteArrayInputStream;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.*;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.levelgen.structure.templatesystem.StructureTemplate;
import static dev.gamebridge.Jsons.*;

/** Validate all declared coordinates and registry references before calling Minecraft's placer. */
record CheckedTemplate(StructureTemplate template,String sha256,List<Integer> size,List<BlockPos> offsets,boolean blockEntities,
                       Map<BlockPos,BlockState> reviewedStates) {
    static String digest(byte[] bytes) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    }
    static List<Integer> point(net.minecraft.core.Vec3i p){return List.of(p.getX(),p.getY(),p.getZ());}
    static BlockPos vector(JsonObject args,String field,int limit) {
        var v=xyz(args,field,limit);
        check(v.x==(int)v.x && v.y==(int)v.y && v.z==(int)v.z,field+" must contain three integers");
        return new BlockPos((int)v.x,(int)v.y,(int)v.z);
    }
    static CheckedTemplate read(Path file,ServerLevel level,JsonObject args,long limit) throws Exception {
        return read(file,level,args,limit,false);
    }
    static CheckedTemplate read(Path file,ServerLevel level,JsonObject args,long limit,boolean reviewed) throws Exception {
        check(Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS) && Files.size(file)<limit,"Missing or oversized structure "+file.getFileName());
        var bytes=Files.readAllBytes(file);
        var hash=digest(bytes);
        check(!args.has("sha256") || hash.equals(str(args,"sha256")),
                file.getFileName()+" sha256 mismatch. Actual "+hash+". Restore the matching NBT.");
        var doc=NbtIo.readCompressed(new ByteArrayInputStream(bytes),NbtAccounter.create(64L*1024*1024));
        var dimensions=doc.getList("size",Tag.TAG_INT);
        check(dimensions.size()==3,"NBT size must contain 3 integers");
        var size=List.of(dimensions.getInt(0),dimensions.getInt(1),dimensions.getInt(2));
        check(size.stream().allMatch(v->v>0 && v<=1024),"Invalid NBT size "+size);
        if (args.has("size"))
            check(size.equals(point(vector(args,"size",1024))),"NBT size expected "+args.get("size")+" actual "+size+". Check marker revision.");
        int count=0;
        if (doc.contains("palettes")) {
            for (var variant:doc.getList("palettes",Tag.TAG_LIST)) {
                int n=palette((ListTag)variant);
                check(count==0 || count==n,"Inconsistent alternative palettes");
                count=n;
            }
        } else count=palette(doc.getList("palette",Tag.TAG_COMPOUND));
        var blocks=doc.getList("blocks",Tag.TAG_COMPOUND);
        Map<BlockPos,BlockState> states=reviewed?new LinkedHashMap<>():Map.of();
        if(reviewed){
            check(!doc.contains("palettes"),"Review requires one deterministic palette");
            check(!doc.contains("entities") || doc.get("entities") instanceof ListTag entities && entities.isEmpty(),
                    "Review forbids template entities in "+file.getFileName());
            check(blocks.size()<=ReviewBlocks.LIMIT,"Too many review cells");
        }
        boolean hasNbt=false;
        var used=new LinkedHashSet<BlockPos>();
        for (int i=0;i<blocks.size();i++) {
            var block=blocks.getCompound(i);
            var pos=block.getList("pos",Tag.TAG_INT);
            check(pos.size()==3,"Invalid pos at blocks["+i+"]");
            var p=new BlockPos(pos.getInt(0),pos.getInt(1),pos.getInt(2));
            check(p.getX()>=0 && p.getX()<size.get(0) && p.getY()>=0 && p.getY()<size.get(1) &&
                  p.getZ()>=0 && p.getZ()<size.get(2),"blocks["+i+"].pos "+p+" outside template "+size);
            check(used.add(p),"Duplicate block at "+p);
            check(block.contains("state",Tag.TAG_INT) && block.getInt("state")>=0 && block.getInt("state")<count,
                    "Invalid palette index at "+p);
            hasNbt|=block.contains("nbt");
            if(reviewed){
                var tag=doc.getList("palette",Tag.TAG_COMPOUND).getCompound(block.getInt("state"));
                var state=NbtUtils.readBlockState(BuiltInRegistries.BLOCK.asLookup(),tag);
                check(!block.contains("nbt") && !state.hasBlockEntity(),
                        "Review forbids block entity data at "+vector(args,"world",30000000).offset(p));
                states.put(p,state);
            }
        }
        var template=level.getStructureManager().readStructure(doc);
        check(size.equals(point(template.getSize())),"Invalid converted template dimensions");
        return new CheckedTemplate(template,hash,size,List.copyOf(used),hasNbt,states);
    }
    private static int palette(ListTag palette) {
        for (int i=0;i<palette.size();i++) {
            CompoundTag state=palette.getCompound(i);
            var id=ResourceLocation.parse(state.getString("Name"));
            var block=BuiltInRegistries.BLOCK.getOptional(id).orElseThrow(()->new IllegalArgumentException("Unknown block "+id+". Install the matching registry."));
            var properties=state.getCompound("Properties");
            for (String key:properties.getAllKeys()) {
                var field=block.getStateDefinition().getProperty(key);
                check(field!=null && field.getValue(properties.getString(key)).isPresent(),
                    "Unknown state "+id+"."+key+"="+properties.getString(key));
            }
        }
        return palette.size();
    }
}
