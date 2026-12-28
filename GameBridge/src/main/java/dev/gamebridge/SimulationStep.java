package dev.gamebridge;

import com.google.gson.*;
import java.util.*;
import net.minecraft.server.ServerTickRateManager;
import net.minecraft.world.entity.Entity;
import static dev.gamebridge.Jsons.*;

/** A single, bounded, server-thread simulation lease. Never advances the clock by hand. */
final class SimulationStep {
    static final int MAX_TICKS=2_400_000;
    private final Lab lab;
    private final ServerTickRateManager manager;
    private final List<StepTarget> targets;
    private final JsonObject request;
    private final Map<Integer,JsonObject> inputs=new TreeMap<>();
    private final float originalRate,targetRate;
    private final long timeoutNanos;
    private final long startGameTime;
    private final String mode;
    private final boolean continuous;
    final String id;
    final boolean background,managed;
    private long started;
    private int executed;
    private final int requested;
    private JsonObject match;
    private String event,ownedTrace;
    private boolean startedSprint, tracing;
    private String error;

    SimulationStep(Lab lab,String key,JsonObject args) throws Exception {
        this.lab=lab;
        id=key;
        manager=lab.level.getServer().tickRateManager();
        check(manager.isFrozen() && !manager.isSteppingForward() && !manager.isSprinting(),
                "Freeze the world and finish existing time controls before stepping");
        originalRate=manager.tickrate();
        background=flag(args,"background",false);
        continuous=flag(args,"continuous",false);
        managed=args.has("speed") || args.has("mode") || args.has("tps") || args.has("timeout") || background;
        request=managed?args.deepCopy():null;
        requested=integer(args,"ticks",1,managed?MAX_TICKS:36000,1);
        check(!args.has("scope") || str(args,"scope").equals("server"),"Only server simulation is supported");
        check(!args.has("speed") || !(args.has("mode") || args.has("tps")),"Choose speed or mode/tps");
        var speed=args.get("speed");
        double rate=0;
        if(speed!=null && speed.isJsonPrimitive() && speed.getAsJsonPrimitive().isNumber()){
            rate=bounded(speed,0.05,500,"speed")*20;
            mode=rate<20?"slow":rate==20?"normal":"rate";
        } else if(managed){
            var value=speed==null?opt(args,"mode",args.has("tps")?"rate":"normal"):str(args,"speed");
            mode=value.equals("max")?"sprint":value;
            check(!args.has("tps") || mode.equals("rate") || mode.equals("slow"),"Unexpected tps");
            rate=switch(mode){
                case "rate" -> bounded(args.get("tps"),1,10000,"tps");
                case "slow" -> num(args,"tps",1,Math.nextDown(20.0f),5);
                case "normal" -> 20;
                case "sprint" -> originalRate;
                default -> throw new IllegalArgumentException("Expected normal, rate, slow or sprint");
            };
        } else {
            mode=continuous?"continuous":"frozen";
            rate=originalRate;
        }
        targetRate=(float)rate;
        if(managed){
            check(!continuous && !args.has("inputs"),"Use ordinary continuous steps for scheduled player input");
            check(!lab.bridge.view.instrument.busy(),"Release client keys and wait for pending input before time control");
            check(!lab.bridge.view.bench.busy(),"Finish frame measurements before time control");
        }
        if(args.has("inputs")){
            check(continuous && lab.trace.active(),"Scheduled input requires continuous stepping and an active trace");
            for(var entry:args.getAsJsonArray("inputs")){
                var input=entry.getAsJsonObject().deepCopy();
                int offset=integer(input,"at",0,requested-1,-1);
                check(offset>=0 && !inputs.containsKey(offset),"Missing or duplicate input offset");
                input.remove("at"); str(input,"action");
                inputs.put(offset,input);
            }
        }
        targets=StepTarget.parse(args.get("until"));
        double fallback=Math.max(30,5+requested*2.2/Math.min(targetRate,20));
        timeoutNanos=(long)(1e9*num(args,"timeout",0.001,10_000_000,fallback));
        startGameTime=lab.level.getGameTime();
    }

    void start() throws Exception {
        started=System.nanoTime();
        if(checkConditions()) return;
        if(targets.stream().anyMatch(t->t.event!=null)){
            if(!lab.trace.active()){
                ownedTrace="step_"+id;
                lab.trace.start(obj("name",ownedTrace,"every",0));
            }
            tracing=true;
        }
        if(mode.equals("sprint")){
            // The native loop decrements before a tick, and may skip that decrement
            // on thaw. Keep one extra tick in reserve so stopSprinting always works
            // at our Post boundary, including the one-tick case.
            startedSprint=true;
            manager.requestGameToSprint(requested+1);
        } else {
            if(targetRate!=originalRate) manager.setTickRate(targetRate);
            if(continuous) manager.setFrozen(false);
            else check(manager.stepGameIfPaused(requested),"Step failed");
        }
    }
    void before(){
        var input=inputs.remove(executed);
        if(input==null) return;
        lab.trace.record("input.scheduled",lab.observer,obj("offset",executed,"request",input));
        try{lab.bridge.view.instrument.request(null,"input",input,lab,System.currentTimeMillis()+65000);}
        catch(Exception ex){lab.trace.record("input.failed",lab.observer,obj("reason",ex.toString()));}
    }
    void countTick(){executed++;}
    boolean watches(Entity subject){
        if(!managed || !tracing) return false;
        for(var target:targets) if(target.watches(subject)) return true;
        return false;
    }
    void observe(JsonObject row,Entity subject){
        if(!tracing || match!=null) return;
        for(var target:targets) if(target.matches(row,subject)){
            match=row.deepCopy();
            if(subject!=null) match.addProperty("entityType",Lab.type(subject));
            event=str(row,"event");
            break;
        }
    }
    boolean matched(){return match!=null;}
    boolean expired(){return System.nanoTime()-started>=timeoutNanos;}
    private boolean checkConditions(){
        for(var target:targets){
            match=target.evaluate(lab,executed);
            if(match!=null) return true;
        }
        return false;
    }
    String boundary(){
        if(tracing && !lab.trace.active()) throw new IllegalStateException("Event trace failed or was stopped");
        if(event!=null) return "event";
        if(checkConditions()) return "condition";
        if(executed>=requested) return targets.isEmpty()?"completed":"tick_limit";
        if(expired()) return "timeout";
        if((startedSprint || continuous) && manager.isFrozen()) return "interrupted";
        if(startedSprint && !manager.isSprinting()) return "interrupted";
        if(!startedSprint && !continuous && !manager.isSteppingForward()) return "interrupted";
        if(manager.tickrate()!=targetRate) return "interrupted";
        return null;
    }
    private void recordError(String issue){
        error=error==null?issue:error+" | "+issue;
    }
    private void cleanup(Runnable action){
        try{action.run();}catch(Exception e){recordError(e.toString());}
    }

    JsonObject finish(String reason,String failure){
        long elapsed=System.nanoTime()-started;
        if(failure!=null) recordError(failure);
        // Each restoration is independent, including when trace I/O fails.
        if(startedSprint) cleanup(manager::stopSprinting);
        cleanup(manager::stopStepping);
        if(manager.tickrate()!=originalRate) cleanup(()->manager.setTickRate(originalRate));
        if(!manager.isFrozen()) cleanup(()->manager.setFrozen(true));
        // stopStepping sends no packet if the server already consumed its last
        // step. A slower client can still have a queue, so explicitly send zero.
        if(managed) cleanup(()->manager.stepGameIfPaused(0));
        if(ownedTrace!=null){
            try{lab.trace.start(obj("stop",true));}catch(Exception e){recordError(e.toString());}
        }
        boolean restored=manager.tickrate()==originalRate && manager.isFrozen()
                && !manager.isSteppingForward() && !manager.isSprinting();
        if(!restored) recordError("Could not restore the simulation clock");
        if(error!=null && (!restored || !reason.equals("interrupted"))) reason="error";
        boolean ok=Set.of("condition","event","completed").contains(reason) || (!managed && reason.equals("tick_limit"));
        var report=metrics(elapsed);
        report.addProperty("ok",ok);
        report.addProperty("state","finished");
        report.addProperty("reason",reason);
        report.addProperty("stopReason",reason.equals("event")?event:reason);
        report.addProperty("restored",restored);
        report.addProperty("restoredTPS",manager.tickrate());
        if(managed) report.add("request",request);
        if(!targets.isEmpty()) report.addProperty("untilMatched",matched());
        if(match!=null) report.add("match",match);
        if(event!=null) report.addProperty("matchedEvent",event);
        if(error!=null) report.addProperty("error",error);
        if(ownedTrace!=null) report.addProperty("trace",ownedTrace+".jsonl");
        return report;
    }
    JsonObject status(){return metrics(System.nanoTime()-started);}
    private JsonObject metrics(long elapsed){
        double seconds=Math.max(1L,elapsed)/1e9;
        double tps=executed/seconds;
        return obj("jobId",id,"session",str(lab.bridge.config,"session"),"state","running","scope","server",
                "dimension",Travel.name(lab.level),"clientSynchronized",false,
                "mode",mode,"background",background,"requestedTicks",requested,"executedTicks",executed,
                "ticks",executed,"tick",lab.time(),"gameTime",lab.level.getGameTime(),"startGameTime",startGameTime,
                "originalTPS",originalRate,"targetTPS",mode.equals("sprint")?null:targetRate,
                "elapsedSeconds",seconds,"timeoutSeconds",timeoutNanos/1e9,
                "averageTPS",tps,"effectiveSpeed",tps/20,"frozen",manager.isFrozen());
    }
}
