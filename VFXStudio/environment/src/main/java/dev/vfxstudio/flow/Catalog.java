package dev.vfxstudio.flow;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import net.minecraft.core.BlockPos;
import net.minecraft.world.phys.Vec3;

final class Catalog {
    private static final String ROOT="/assets/vfxstudio_flow/";
    private static final Gson GSON=new Gson();
    private record Manifest(String format,String id,String revision,List<Reference> dependencies){}
    private record Reference(String id,String revision,String path,String sha256){}
    record Gate(int[] at,String block){}
    record Style(double speed,int count,double trail,double glow,String base,String tip){}
    record Path(String uid,double[][] points,double[] arcLength,boolean closed){}
    record Line(String format,String id,String dimension,int[] origin,String structureId,String structureRevision,
                String instanceId,String placementRevision,Path path,List<Gate> activation,Style style) {}

    static final class Stream {
        final Line data;
        final Vec3[] points;
        final BlockPos[] gates;
        final double length;
        final int base,tip;
        Stream(Line line){
            data=line;
            var p=line.path();
            var s=line.style();
            check(line.format().equals("vfx-line/1")&&line.origin().length==3,"format / origin");
            check(line.structureRevision().matches("[a-f0-9]{64}")&&line.placementRevision().matches("[a-f0-9]{64}"),"revision");
            check(p.points().length>=2&&p.points().length<=100000&&p.points().length==p.arcLength().length,"points");
            check(s.speed()>=.001&&s.speed()<=4&&s.trail()>=.01&&s.trail()<=64&&s.glow()>=0&&s.glow()<=4&&
                    s.count()>0&&s.count()<=64,"style");
            check(s.base().matches("#[a-fA-F0-9]{6}")&&s.tip().matches("#[a-fA-F0-9]{6}"),"color");
            base=Integer.parseInt(s.base().substring(1),16);
            tip=Integer.parseInt(s.tip().substring(1),16);
            int[] o=line.origin();
            BlockPos origin=new BlockPos(o[0],o[1],o[2]);
            check(!line.activation().isEmpty()&&line.activation().size()<=8,"activation");
            gates=new BlockPos[line.activation().size()];
            for(int i=0;i<gates.length;i++){
                int[] g=line.activation().get(i).at();
                gates[i]=origin.offset(g[0],g[1],g[2]);
            }
            points=new Vec3[p.points().length];
            double d=0;
            for(int i=0;i<points.length;i++){
                var v=p.points()[i];
                Vec3 world=new Vec3(v[0]+o[0],v[1]+o[1],v[2]+o[2]);
                points[i]=world;
                if(i>0)d+=points[i-1].distanceTo(world);
                check(Math.abs(d-p.arcLength()[i])<=Math.max(.00001,d*.000001)
                        &&(i==0?p.arcLength()[0]==0:p.arcLength()[i]>p.arcLength()[i-1]),"arcLength["+i+"]");
            }
            length=p.arcLength()[points.length-1];
            check(length>0&&(!p.closed()||points[0].equals(points[points.length-1])),"closed path");
        }
        Vec3 at(double distance){
            double[] arc=data.path().arcLength();
            double d=data.path().closed()?wrap(distance,length):Math.clamp(distance,0,length);
            int hi=arc.length-1,lo=0;
            while(hi>lo+1){
                int mid=(lo+hi)>>>1;
                if(arc[mid]<=d)lo=mid;else hi=mid;
            }
            return points[lo].lerp(points[hi],(d-arc[lo])/(arc[hi]-arc[lo]));
        }
        static double wrap(double value,double period){return (value%period+period)%period;}
    }
    private static byte[] bytes(String path)throws IOException{
        try(var in=Catalog.class.getResourceAsStream(ROOT+path)){
            if(in==null)throw new IOException("Missing "+path);
            byte[] data=in.readNBytes(8388609);
            check(data.length<=8388608,path+" exceeds 8 MiB");
            return data;
        }
    }
    private static void check(boolean pass,String field){
        if(!pass)throw new IllegalArgumentException(field+" · invalid flow asset, rebuild from web-placement/1");
    }
    static List<Stream> load(){
        try{
            Manifest m=GSON.fromJson(new String(bytes("streams.json"),StandardCharsets.UTF_8),Manifest.class);
            check(m.format().equals("vfx-streams/1")&&m.dependencies().size()<=512,"streams.json");
            List<Stream> streams=new ArrayList<>();
            Set<String> keys=new HashSet<>();
            for(var ref:m.dependencies()){
                check(ref.path().matches("lines/[0-9]{4}\\.json"),"streams.json.path");
                byte[] raw=bytes(ref.path());
                var actual=HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw));
                check(ref.sha256().equals(actual),ref.path()+" SHA-256 expected "+ref.sha256()+" actual "+actual);
                var line=GSON.fromJson(new String(raw,StandardCharsets.UTF_8),Line.class);
                check(line.id().equals(ref.id()),ref.path()+" id");
                check(keys.add(line.dimension()+"\0"+line.instanceId()+"\0"+line.path().uid()),"duplicate instance / path");
                streams.add(new Stream(line));
            }
            return List.copyOf(streams);
        }catch(Exception e){throw new IllegalStateException("VFXStudio Flow failed to load",e);}
    }
}
