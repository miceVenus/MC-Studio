"""A real JVM boundary. Use a persistent living target because scripted players log out on stop."""
from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path

from .report import report
from .runner import metrics, save
from .spec import assess, require


def exercise(name,output,visible,*,after_hit=False):
    from gamebridge.client import Bridge
    from gamebridge.launcher import create
    b=Bridge(name)
    folder=Path(output).resolve()/("restart-"+time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
    key="CRAB-SAVE"
    dest=folder/key
    dest.mkdir(parents=True)
    camera={"pos": [-9,5.3,7.5],"look": [0,1.58,1.8],"fov": 36,"frames": 15}
    start=time.monotonic()
    frames=[]
    ctx={}
    def shot(label,t):
        frame=b.call("photo",name=label,frames=8)
        shutil.copyfile(frame.pop("file"),dest/(label+".png"))
        ctx[label]={"client":frame,"server":b.call("inspect")}
        frames.append({"tick":t,"file":label+".png","key":True,"view":label})

    b.call("reset")
    b.call("spawn",id="crab",type="entitystudio:crystal_crab",ai=False,pos=[0,0,0])
    b.call("spawn",id="target",type="minecraft:cow",ai=False,pos=[0,0,3.65],yaw=180)
    b.call("modify",id="crab",hp=41)
    b.step(3)
    b.call("camera",**camera)
    clip="tidal_crush" if after_hit else "slam"
    paused=25 if after_hit else 9
    b.call("plugin",plugin="entitystudio",id="crab",action="cast",target="target",clip=clip)
    b.step(paused)
    shot("before",0)
    ctx["save"]=b.call("save")
    ctx["clock"]=b.call("status")
    ctx["oldSession"]=b.meta["session"]
    save(dest/"state.json",ctx)
    b.stop()
    info=create(name,reopen=True,visible=visible,wait=False)
    b=Bridge(name)
    require(info["session"]!=ctx["oldSession"],"Expected a new JVM session")
    status=b.wait_ready(300)
    ctx["resumed"]=status
    save(folder/"environment.json",b.meta)
    b.call("camera",**camera)
    shot("reopened",0)
    trace=b.call("trace",name="continued")
    try:
        ctx["step"]=b.call("step",ticks=24,until=["skill.knockback" if after_hit else "impact"])
        shot("impact",ctx["step"]["ticks"])
        final=b.step(12 if after_hit else 20)
        shot("recovery",final["tick"])
    finally:
        b.call("trace",stop=True)
    shutil.copyfile(trace["file"],dest/"events.jsonl")
    events=[json.loads(line) for line in (dest/"events.jsonl").read_bytes().splitlines()]
    expectations=[
        {"path":"resumed.gameTime","eq":"$clock.gameTime","note":"加载过程没有偷走模拟刻"},
        {"path":"before.server.crab.state.frame","eq":paused},
        {"path":"reopened.server.crab.state.frame","eq":paused},
        {"path":"reopened.server.crab.state.clip","eq":clip},
        {"path":"reopened.server.crab.uuid","eq":"$before.server.crab.uuid"},
        {"path":"reopened.server.target.uuid","eq":"$before.server.target.uuid"},
        {"path":"reopened.server.crab.hp","eq":41},
        {"path":"reopened.server.crab.state.center","eq":"$before.server.crab.state.center"},
        {"path":"reopened.client.entities.crab.visual.frame","eq":paused},
        {"path":"recovery.server.crab.state.cooldown","eq":46}
    ]
    if after_hit:
        expectations += [
            {"path": "step.ticks", "eq": 3},
            {"path": "impact.client.entities.crab.visual.frame", "eq": 28},
            {"path": "before.server.target.hp", "eq": 2},
            {"path": "recovery.server.target.hp", "eq": 2},
            {"event": "impact", "actor": "crab", "count": 0},
            {"event": "damage", "actor": "target", "count": 0},
            {"event": "skill.knockback", "actor": "crab", "at": 3, "count": 1, "where": {"count": 1}},
            {"event": "skill.end", "actor": "crab", "count": 1, "at": 15},
        ]
    else:
        expectations += [
            {"path": "step.ticks", "eq": 7},
            {"path": "impact.client.entities.crab.visual.frame", "eq": 16},
            {"event": "impact", "actor": "crab", "at": 7, "count": 1},
            {"event": "damage", "actor": "target", "count": 1},
            {
                "event": "damage",
                "actor": "target",
                "at": 7,
                "where": {"source": "crab", "amount": 8},
                "count": 1,
            },
            {"event": "skill.end", "actor": "crab", "count": 1, "at": 27},
        ]
    checks = [assess(test, ctx, events) for test in expectations]
    ok = all(test["ok"] for test in checks)
    title="命中后第 25 刻存档 · 读档复核第 28 刻击退" if after_hit else "蓄力第 9 tick 存档 · 关闭进程 · 读档再推进 7 tick"
    case={"id":key,"title":title,"folder":key,
          "ok":ok,"metrics":metrics(events),"checks":checks,"frames":frames,
          "ticks":final["tick"],"seconds":round(time.monotonic()-start,2),
          "actions":[{"command":"battlestudio restart-test"+(" --after-hit" if after_hit else "")}]}
    result={"id":"crab_save","title":"水晶螃蟹 · 跨进程恢复","run":folder.name,"profile":status["profile"],
            "seed":status["seed"],"jars":len(b.meta["mods"]),"session":b.meta["session"],"cases":[case],
            "expected":1,"passed":int(ok),"ok":ok}
    save(dest/"input.json",{"expect":expectations,"actions":case["actions"]})
    save(dest/"state.json",ctx)
    save(dest/"result.json",case)
    save(folder/"results.json",result)
    path=report(folder,result)
    return {"ok":ok,"report":str(path),"assertions":len(checks),"failed":[v for v in checks if not v["ok"]]}
