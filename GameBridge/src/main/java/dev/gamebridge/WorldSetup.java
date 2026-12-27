package dev.gamebridge;

import com.google.gson.*;
import com.mojang.serialization.Dynamic;
import java.util.*;
import net.minecraft.nbt.NbtOps;
import net.minecraft.world.Difficulty;
import net.minecraft.world.level.*;
import static dev.gamebridge.Jsons.*;

/** Use registered gamerules (including mods) before the first spawn chunk is generated. */
final class WorldSetup {
    static JsonObject config(GameBridge bridge) {
        if (bridge.config.has("worldSettings")) return bridge.config.getAsJsonObject("worldSettings");
        return obj("preset","laboratory","arena","reef","rules",obj());
    }
    static LevelSettings level(String name,JsonObject cfg) {
        var tag=new GameRules().createTag();
        for (var pair:cfg.getAsJsonObject("rules").entrySet()) {
            String key=pair.getKey();
            var value=pair.getValue().getAsJsonPrimitive();
            check(tag.contains(key),"Unknown game rule "+key);
            var old=tag.getString(key);
            boolean bool=old.equals("true") || old.equals("false");
            check(bool?value.isBoolean():value.isNumber(),"Invalid type for "+key);
            tag.putString(key,value.getAsString());
        }
        var rules=new GameRules(new Dynamic<>(NbtOps.INSTANCE,tag));
        return new LevelSettings(name,GameType.valueOf(opt(cfg,"gameMode","spectator").toUpperCase(Locale.ROOT)),false,
                Difficulty.valueOf(opt(cfg,"difficulty","normal").toUpperCase(Locale.ROOT)),flag(cfg,"allowCommands",true),
                rules,WorldDataConfiguration.DEFAULT);
    }
    static JsonObject read(Lab lab) {
        var s=lab.level.getServer();
        var data=s.getWorldData();
        var opts=data.worldGenOptions();
        var tag=lab.level.getGameRules().createTag();
        var rules=obj();
        for(String key:new TreeSet<>(tag.getAllKeys())){
            var value=tag.getString(key);
            if(value.equals("true") || value.equals("false"))rules.addProperty(key,Boolean.parseBoolean(value));
            else try {rules.addProperty(key,Integer.parseInt(value));}
            catch(NumberFormatException ex){rules.addProperty(key,value);}
        }
        var cfg=config(lab.bridge);
        var effective=obj("generateStructures",opts.generateStructures(),"bonusChest",opts.generateBonusChest(),
            "allowCommands",data.isAllowCommands(),"difficulty",data.getDifficulty().getKey(),
            "gameMode",lab.observer.gameMode.getGameModeForPlayer().getName(),"defaultMode",data.getGameType().getName(),
            "rules",rules,"frozen",s.tickRateManager().isFrozen());
        var diff=new JsonObject();
        for(var e:cfg.entrySet()){
            String key=e.getKey();
            if(key.equals("rules")){
                for(var r:e.getValue().getAsJsonObject().entrySet())
                    if(!r.getValue().equals(rules.get(r.getKey())))diff.add("rules."+r.getKey(),rules.get(r.getKey()));
            } else if(effective.has(key) && !e.getValue().equals(effective.get(key)))diff.add(key,effective.get(key));
        }
        return obj("requested",cfg,"effective",effective,"differences",diff,"reopened",flag(lab.bridge.config,"reopen",false));
    }
}
