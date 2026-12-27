package dev.gamebridge;

import com.google.gson.*;
import java.io.IOException;
import java.nio.file.*;
import java.util.Locale;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.AABB;

final class Jsons {
    static final Gson GSON = new GsonBuilder().disableHtmlEscaping().create();
    // Exactly one integrated lab and one active coordinate system per isolated JVM.
    static final Vec3 HOME = new Vec3(.5, 208, .5);
    static volatile Vec3 ORIGIN = HOME;

    private Jsons() {}
    static JsonObject obj(Object... values) {
        var result = new JsonObject();
        for (int i=0; i<values.length; i+=2)
            result.add((String)values[i], GSON.toJsonTree(values[i+1]));
        return result;
    }
    static void write(Path path, JsonObject value) throws IOException {
        Path tmp=path.resolveSibling(path.getFileName()+".pending");
        Files.writeString(tmp,GSON.toJson(value));
        Files.move(tmp,path,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);
    }
    static void check(boolean condition, String message) {
        if (!condition) throw new IllegalArgumentException(message);
    }
    static String str(JsonObject args, String field) {
        check(args.has(field) && args.get(field).isJsonPrimitive()
                && args.getAsJsonPrimitive(field).isString(), "Expected string: "+field);
        return args.get(field).getAsString();
    }
    static String opt(JsonObject a,String key,String value) {
        return a.has(key)?str(a,key):value;
    }
    static String label(JsonObject a,String k) {
        String id=str(a,k);
        check(id.matches("[a-zA-Z0-9_][a-zA-Z0-9_-]{0,47}"),"Invalid label: "+k);
        return id;
    }
    static boolean flag(JsonObject a,String key,boolean fallback) {
        if (!a.has(key)) return fallback;
        check(a.get(key).isJsonPrimitive() && a.getAsJsonPrimitive(key).isBoolean(),key+" must be boolean");
        return a.get(key).getAsBoolean();
    }
    static double bounded(JsonElement el, double lo, double hi, String label) {
        check(el!=null && el.isJsonPrimitive() && el.getAsJsonPrimitive().isNumber(), "Expected number: "+label);
        double n=el.getAsDouble();
        check(Double.isFinite(n) && lo<=n && n<=hi,label+" outside ["+lo+", "+hi+"]");
        return n;
    }
    static double num(JsonObject a,String key,double lo,double hi,double fallback) {
        return a.has(key)?bounded(a.get(key),lo,hi,key):fallback;
    }
    static int integer(JsonObject a,String key,int lo,int hi,int def) {
        double n=num(a,key,lo,hi,def);
        check(n==(int)n,key+" must be an integer");
        return (int)n;
    }
    static Vec3 xyz(JsonObject a, String key, double max) {
        check(a.has(key) && a.get(key).isJsonArray(), "Expected vector: "+key);
        JsonArray p=a.getAsJsonArray(key);
        check(p.size()==3,key+" must contain [x,y,z]");
        return new Vec3(bounded(p.get(0),-max,max,key),bounded(p.get(1),-max,max,key),bounded(p.get(2),-max,max,key));
    }
    static Vec3 pos(JsonObject a,String key) {return ORIGIN.add(xyz(a,key,32));}
    static double[] vec(Vec3 v) {return new double[]{v.x,v.y,v.z};}
    static double[] relative(Vec3 v) {return vec(v.subtract(ORIGIN));}
    static double[] box(AABB b) {
        return new double[]{b.minX-ORIGIN.x,b.minY-ORIGIN.y,b.minZ-ORIGIN.z,b.maxX-ORIGIN.x,b.maxY-ORIGIN.y,b.maxZ-ORIGIN.z};
    }
    static String lower(Enum<?> value) { return value.name().toLowerCase(Locale.ROOT); }
}
