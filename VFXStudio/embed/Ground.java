package studio.embed;

import java.util.Arrays;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.world.phys.Vec3;

/** Sample only loaded columns once per cast. Clip each warning quad to the corresponding ground tiles. */
public final class Ground {
    private Ground(){}
    public static Telegraph.Shape circle(ClientLevel level,Vec3 center,double radius,int range,int rgb){
        return project(level,center,radius,range,Telegraph.circle(radius,rgb));
    }

    public static Telegraph.Shape project(ClientLevel level,Vec3 center,double extent,int range,Telegraph.Shape pattern){
        if(!(extent>0 && extent<=24) || range<0 || range>8)
            throw new IllegalArgumentException("Expected a reach up to 24 and a vertical search from 0 to 8");
        int x0=(int)Math.floor(center.x-extent),z0=(int)Math.floor(center.z-extent);
        int width=(int)Math.ceil(center.x+extent)-x0,depth=(int)Math.ceil(center.z+extent)-z0;
        double[] heights=new double[width*depth];
        Arrays.fill(heights,Double.NaN);
        var pos=new BlockPos.MutableBlockPos();
        for(int z=0;z<depth;z++)for(int x=0;x<width;x++){
            int top=(int)Math.floor(center.y+range);
            pos.set(x+x0,top,z+z0);
            if(!level.getChunkSource().hasChunk((x+x0)>>4,(z+z0)>>4))continue;
            for(int y=top;y>=Math.floor(center.y-range)-1;y--){
                pos.setY(y);
                var collision=level.getBlockState(pos).getCollisionShape(level,pos);
                if(collision.isEmpty())continue;
                double offset=y+collision.max(Direction.Axis.Y)-center.y;
                if(Math.abs(offset)<=range+1e-6)heights[z*width+x]=offset;
                break;
            }
        }
        double ox=center.x-x0,oz=center.z-z0;
        return (progress,out)->pattern.draw(progress,new Tiles(width,depth,ox,oz,heights,out));
    }

    // Interleaved XZ coordinates. A convex quad clipped by four planes has at most eight corners.
    private static final class Tiles implements Telegraph.Vertex {
        final double[] src=new double[8],a=new double[24],b=new double[24],heights;
        final int width,depth;
        final double ox,oz;
        final Telegraph.Vertex out;
        private int n;
        Tiles(int width,int depth,double ox,double oz,double[] heights,Telegraph.Vertex out){
            this.width=width;this.depth=depth;this.ox=ox;this.oz=oz;this.heights=heights;this.out=out;
        }
        public void at(double x,double y,double z,int color){
            src[n++]=x+ox;src[n++]=z+oz;
            if(n<8)return;
            n=0;
            double left=src[0],right=left,back=src[1],front=back;
            for(int i=2;i<8;i+=2){
                left=Math.min(left,src[i]);right=Math.max(right,src[i]);
                back=Math.min(back,src[i+1]);front=Math.max(front,src[i+1]);
            }
            for(int j=Math.max(0,(int)Math.floor(back));j<front && j<depth;j++){
                for(int i=Math.max(0,(int)Math.floor(left));i<right && i<width;i++){
                    double h=heights[j*width+i]+y;
                    if(!Double.isFinite(h))continue;
                    int size=clip(src,8,a,0,i,1);
                    size=clip(a,size,b,0,i+1,-1);
                    size=clip(b,size,a,1,j,1);
                    size=clip(a,size,b,1,j+1,-1);
                    if(size<6)continue;
                    if(size==8){
                        for(int k=0;k<8;k+=2)out.at(b[k]-ox,h,b[k+1]-oz,color);
                    }else for(int k=2;k<size-2;k+=2){
                        out.at(b[0]-ox,h,b[1]-oz,color);
                        out.at(b[k]-ox,h,b[k+1]-oz,color);
                        out.at(b[k+2]-ox,h,b[k+3]-oz,color);
                        out.at(b[0]-ox,h,b[1]-oz,color);
                    }
                }
            }
        }
        static int clip(double[] in,int size,double[] out,int axis,int bound,int sign){
            if(size<6)return 0;
            int count=0;
            for(int p=size-2,q=0;q<size;p=q,q+=2){
                double u=(in[p+axis]-bound)*sign, v=(in[q+axis]-bound)*sign;
                if((u<0 && v>0)||(u>0 && v<0)){
                    double t=u/(u-v);
                    out[count++]=in[p]+(in[q]-in[p])*t;
                    out[count++]=in[p+1]+(in[q+1]-in[p+1])*t;
                }
                if(v>=0){out[count++]=in[q];out[count++]=in[q+1];}
            }
            return count;
        }
    }
}
