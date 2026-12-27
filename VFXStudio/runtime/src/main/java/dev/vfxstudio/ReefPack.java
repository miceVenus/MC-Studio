package dev.vfxstudio;

import com.google.gson.Gson;
import dev.entitystudio.EntityStudio;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import studio.embed.VfxClip;

/** Immutable runtime-only catalog. No project directories are consulted during gameplay. */
public final class ReefPack {
    static final Gson JSON = new Gson();
    public record Binding(String entity, String clip, String cueId, Integer stage, String signal,
                          String effect, String socket, String mode, int offsetTicks, String stop) {}
    record Input(String id, String revision, String path, String sha256) {}
    record Document(String format, String id, String revision, String entity, String entityRevision,
                    List<Input> dependencies, List<Binding> bindings) {}
    private static final String ROOT = "/assets/vfxstudio/reef/";
    private final Document doc;
    private final Map<String,VfxClip> clips;
    private final Map<String,Binding> selectors;
    public String revision() { return doc.revision(); }
    public String entityRevision() { return doc.entityRevision(); }
    public String entity() { return doc.entity(); }
    public Set<String> effects() { return clips.keySet(); }
    public VfxClip get(String name) { return clips.get(name); }

    private static byte[] read(String path, int limit) throws IOException {
        try (var input = ReefPack.class.getResourceAsStream(ROOT+path)) {
            if (input==null) throw new IOException("Missing "+ROOT+path+". Rebuild the effect pack.");
            byte[] bytes = input.readNBytes(limit+1);
            if(bytes.length>limit) throw new IOException("Oversize resource "+path);
            return bytes;
        }
    }
    private static void check(boolean test, String explanation) {
        if (!test) throw new IllegalStateException("VFXStudio: "+explanation+". Rebuild against the installed interface.zip.");
    }
    public ReefPack() {
        try {
            doc = JSON.fromJson(new String(read("runtime.json", 1024*1024), StandardCharsets.UTF_8),Document.class);
            check(doc.format.equals("web-vfx-bindings/1"),"runtime.json.format expects web-vfx-bindings/1, got "+doc.format);
            check(doc.revision.matches("[a-f0-9]{64}"),"runtime.json.revision");
            Map<String,VfxClip> assets = new HashMap<>();
            for (Input d:doc.dependencies) {
                check(d.path.matches("clips/[a-z][a-z_0-9]*\\.vfxclip"),"runtime.json.dependencies.path "+d.path);
                byte[] bytes = read(d.path,65*1024*1024);
                String sha = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
                check(sha.equals(d.sha256),d.path+" expected hash "+d.sha256+", got "+sha);
                var clip=VfxClip.load(new ByteArrayInputStream(bytes));
                check(d.id.equals(clip.id)&&assets.put(d.id,clip)==null,d.path+" expected unique "+d.id+", got "+clip.id);
            }
            clips=Map.copyOf(assets);
            Map<String,Binding> rules=new HashMap<>();
            for(Binding b:doc.bindings) {
                String key = key(b.clip,b.cueId,b.stage);
                check(Objects.equals(doc.entity,b.entity)&&clips.containsKey(b.effect),"bindings "+key+" missing "+b.effect);
                check(Set.of("follow","snapshot").contains(b.mode)&&Set.of("clear","impact","lifetime").contains(b.stop)
                      && b.offsetTicks>=0 && b.offsetTicks<=200, "unsupported playback mode at "+key);
                check(rules.put(key,b)==null,"duplicate selector "+key);
            }
            selectors=Map.copyOf(rules);
        } catch(Exception error) {
            throw new IllegalStateException("Unable to load VFXStudio runtime",error);
        }
    }
    public void checkEntity() {
        var entry=EntityStudio.SPECIES.get(doc.entity);
        check(entry!=null,"missing entity "+doc.entity);
        var def=entry.def();
        check(def.revision().equals(doc.entityRevision),"runtime.json.entityRevision expected "+doc.entityRevision+", got "+def.revision());
        for (Binding b:doc.bindings) {
            check(def.cues(b.clip).stream().anyMatch(c->c.track().equals("fx")&&c.id().equals(b.cueId)&&c.action().equals(b.signal)),
                  "missing cue "+b.clip+"/"+b.cueId);
            check(b.socket.equals("$aim")||b.socket.equals("$root")||def.sockets().containsKey(b.socket),"unknown socket "+b.socket);
        }
    }
    private static String key(String clip,String cue,Integer stage) {
        return clip+"\0"+cue+"\0"+(stage==null?"*":stage.toString());
    }
    public Binding select(String clip,String cue,int stage) {
        var exact=selectors.get(key(clip,cue,stage));
        return exact!=null?exact:selectors.get(key(clip,cue,null));
    }
}
