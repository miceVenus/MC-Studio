import java.awt.image.BufferedImage;
import javax.imageio.ImageIO;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;

/** Read original same-pose PNG triples. No postprocessing or resampling of the images. */
public final class ReadPixels {
    static int diff(int a,int b) {
        int d=0;
        for(int i=0;i<24;i+=8)d=Math.max(d,Math.abs(((a>>i)&255)-((b>>i)&255)));
        return d;
    }
    static double y(int v){return ((v>>16)&255)*.2126+((v>>8)&255)*.7152+(v&255)*.0722;}
    static BufferedImage read(String f)throws IOException{
        try(var in=Files.newInputStream(Path.of(f))){
            var input=ImageIO.createImageInputStream(in);
            try(input){
                var reader=ImageIO.getImageReadersByFormatName("PNG").next();
                try{
                    reader.setInput(input);
                    if(reader.getWidth(0)>3840||reader.getHeight(0)>2160)throw new IOException("Invalid dimensions");
                    return reader.read(0);
                }finally{reader.dispose();}
            }
        }
    }
    public static void main(String[] args)throws Exception{
        ImageIO.setUseCache(false);
        var src=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.UTF_8));
        for(String line;(line=src.readLine())!=null;){
            String[] f=line.split("\t");
            var on=read(f[0]);var off=read(f[1]);var again=read(f[2]);
            int w=on.getWidth(),h=on.getHeight();
            if(w!=off.getWidth()||w!=again.getWidth()||h!=off.getHeight()||h!=again.getHeight())throw new IOException("Size mismatch");
            int n=0,strong=0,noise=0,left=w,top=h,right=-1,bottom=-1;
            long delta=0;
            var mask=new BufferedImage(w,h,BufferedImage.TYPE_INT_RGB);
            for(int j=0;j<h;j++)for(int i=0;i<w;i++){
                int a=on.getRGB(i,j),b=off.getRGB(i,j),c=again.getRGB(i,j);
                int drift=diff(a,c);
                if(drift>8){noise++;continue;}
                int signal=Math.min(diff(a,b),diff(c,b));
                if(signal<16 || signal<3*drift)continue;
                mask.setRGB(i,j,signal>=48?0xffb34e:0x55d4ca);
                n++;if(signal>=48)strong++;
                delta+=Math.round(Math.abs(y(a)-y(b)));
                left=Math.min(left,i);top=Math.min(top,j);right=Math.max(right,i);bottom=Math.max(bottom,j);
            }
            var buf=new ByteArrayOutputStream();
            ImageIO.write(mask,"png",buf);
            System.out.println(w+" "+h+" "+n+" "+strong+" "+noise+" "+delta+" "+left+" "+top+" "+right+" "+bottom+
                "\t"+java.util.Base64.getEncoder().encodeToString(buf.toByteArray()));
        }
    }
}
