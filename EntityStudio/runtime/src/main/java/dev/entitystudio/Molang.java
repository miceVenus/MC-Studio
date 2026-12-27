package dev.entitystudio;

import java.util.Map;

/** Numeric stack programs produced by EntityStudio. No dynamic calls or Java source evaluation. */
public final class Molang {
    private Molang(){}
    public record Driver(int axis,String[][] programs,double[][] weights) {}

    static double eval(String[] program,double tick,Map<String,Double> q,double[] stack){
        int n=0;
        for(String op:program){
            if(op.startsWith("#")){stack[n++]=Double.parseDouble(op.substring(1));continue;}
            if(op.startsWith("@")){
                String key=op.substring(1);
                double fallback=key.equals("life_time")?tick/20:key.equals("is_on_ground")?1:
                        key.equals("health")||key.equals("max_health")?20:0;
                stack[n++]=key.equals("anim_time")?tick/20:q.getOrDefault(key,fallback);
                continue;
            }
            int arity=switch(op){
                case "?","lerp","clamp"->3;
                case "neg","!","sin","cos","asin","acos","atan","abs","sqrt","floor","ceil","round","trunc"->1;
                default->2;
            };
            n-=arity;
            double a=stack[n],b=arity>1?stack[n+1]:0,c=arity>2?stack[n+2]:0;
            double v=switch(op){
                case "neg"->-a; case "!"->a==0?1:0;
                case "sin"->Math.sin(Math.toRadians(a));case "cos"->Math.cos(Math.toRadians(a));
                case "asin"->Math.toDegrees(Math.asin(Math.clamp(a,-1,1)));
                case "acos"->Math.toDegrees(Math.acos(Math.clamp(a,-1,1)));
                case "atan"->Math.toDegrees(Math.atan(a));case "atan2"->Math.toDegrees(Math.atan2(a,b));
                case "abs"->Math.abs(a);case "sqrt"->Math.sqrt(Math.max(a,0));
                case "floor"->Math.floor(a);case "ceil"->Math.ceil(a);
                case "round"->Math.floor(a+.5);case "trunc"->a<0?Math.ceil(a):Math.floor(a);
                case "+"->a+b; case "-"->a-b; case "*"->a*b; case "/"->b==0?0:a/b;
                case "%"->b==0?0:a%b; case "pow"->Math.pow(a,b);
                case "=="->a==b?1:0;case "!="->a!=b?1:0;
                case "<"->a<b?1:0;case ">"->a>b?1:0;case "<="->a<=b?1:0;case ">="->a>=b?1:0;
                case "&&"->a!=0&&b!=0?1:0;case "||"->a!=0||b!=0?1:0;
                case "min"->Math.min(a,b);case "max"->Math.max(a,b);
                case "?"->a!=0?b:c;case "lerp"->a+(b-a)*c;case "clamp"->Math.min(Math.max(a,b),c);
                default->throw new IllegalArgumentException("Unexpected expression instruction: "+op);
            };
            stack[n++]=Double.isFinite(v)?v:0;
        }
        return stack[0];
    }
    private static double at(Driver d,int i,double t,Map<String,Double> q,double[] stack){
        var row=d.weights()[Math.clamp(i,0,d.weights().length-1)];
        double value=0;
        for(int k=0;k<row.length;k+=2)
            value+=eval(d.programs()[(int)row[k]],t,q,stack)*row[k+1];
        return value;
    }
    private static final ThreadLocal<double[]> STACK=ThreadLocal.withInitial(()->new double[192]);
    public static void apply(Driver[] drivers,double[] dest,double t,Map<String,Double> q){
        if(drivers==null)return;
        double[] stack=STACK.get();
        int i=(int)Math.floor(t);
        for(Driver d:drivers){
            int axis=d.axis();
            double value=at(d,i,t,q,stack);
            if(i!=t && d.weights().length>1)value+=(at(d,i+1,t,q,stack)-value)*(t-i);
            if(!Double.isFinite(value))value=axis>=6?1:0;
            dest[axis]=axis>=6?Math.clamp(value,.0001,32):Math.clamp(value,-36000,36000)*(axis==2||axis==4||axis==5?-1:1);
        }
    }
}
