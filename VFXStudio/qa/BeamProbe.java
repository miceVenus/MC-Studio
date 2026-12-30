import java.io.*;
import java.nio.file.*;
import java.util.HashMap;
import studio.embedded.vfx.HelixBeam;

/** Read exported HBX1 with the actual portable Java sampler. Stream the emitted primitives back to the caller. */
public final class BeamProbe {
    public static void main(String[] args) throws IOException {
        var beam=HelixBeam.load(Files.newInputStream(Path.of(args[0])),args[1]);
        var in=new DataInputStream(new BufferedInputStream(System.in));
        var out=new DataOutputStream(new BufferedOutputStream(System.out));
        int frames=in.readInt();
        for(int i=0;i<frames;i++){
            double tick=in.readDouble();
            var points=new HashMap<String,HelixBeam.Point>();
            for(String key:beam.bindings)points.put(key,new HelixBeam.Point(in.readDouble(),in.readDouble(),in.readDouble()));
            beam.sample(tick,points::get,(role,a,b,width,argb)->{
                try{
                    out.writeByte(role.ordinal());
                    for(double value:new double[]{a.x(),a.y(),a.z(),b.x(),b.y(),b.z(),width})out.writeDouble(value);
                    out.writeInt(argb);
                }catch(IOException ex){throw new UncheckedIOException(ex);}
            });
            out.writeByte(255);
        }
        out.flush();
    }
}
