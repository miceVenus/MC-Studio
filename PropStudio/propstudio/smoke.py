"""Reproducible acceptance checks against the workshop lab jar in a disposable GameBridge world."""

from __future__ import annotations

import math
from pathlib import Path

from .live import Live
from .validation import dump, require

DRAWER = (0, 0, 0)
TWIN = (-2, 0, 0)
CASE = (-1, 0, 0)
CHAIR = (3, 0, 0)
TEA = (4, 0, 0)
DISH = (4, 1, 0)
SUPPORT = (5, 1, -1)
LAMP = (5, 1, 0)
PRISM = (5, 0, 0)
BARRIER = (0, 0, 1)
CEILING = (3, 1, 0)
BLOCKS = {
    DRAWER: "walnut_drawer",
    TWIN: "twin_drawers",
    CASE: "keepsake_cabinet",
    CHAIR: "rocking_chair",
    TEA: "tea_cabinet",
    DISH: "raspberry_slices",
    PRISM: "sugar_prism",
    SUPPORT: "minecraft:stone",
    LAMP: "carriage_lamp",
}
NPC = "prop_resident"
FIRST = "prop_first"
SECOND = "prop_second"
PLAYERS = (FIRST, SECOND)


class Acceptance(Live):
    def setup(self, out):
        self.out = Path(out).resolve()
        self.out.mkdir(parents=True, exist_ok=False)
        self.report = {**self.metadata(), "checks": [], "images": []}
        self.placed = {}
        self.actors = []
        self.check(
            set(t for t in BLOCKS.values() if ":" not in t).issubset(self.pack.blocks), "workshop preset"
        )

    def check(self, passed, label, **data):
        if not passed:
            raise ValueError(f"Live check failed: {label} {data}")
        self.report["checks"].append({"test": label, **data})

    def snap(self, tag, eye, target, fov=40):
        path = self.screenshot(tag, eye, target, fov)
        (self.out / (tag + ".png")).write_bytes(path.read_bytes())
        self.report["images"].append(tag + ".png")

    def put(self, pos, key, **state):
        self.block(pos, key, **state)
        if key != "minecraft:air":
            self.placed[pos] = key if ":" in key else self.pack.ns + ":" + key

    def clean(self):
        for name in reversed(self.actors):
            self.call("remove", id=name)
        for pos, kind in reversed(self.placed.items()):
            if self.block(pos)["type"] == kind:
                self.block(pos, "minecraft:air")
        self.step(2)

    def fresh(self, positions):
        require(
            not self.status["actors"] and not self.ask("pages", client=True)["roots"],
            "Use a fresh benchmark session for the workshop checks",
        )
        for pos in positions:
            require(self.block(pos)["type"] == "minecraft:air", f"Occupied test cell {pos}")

    def command(self, pos, opened, *, part="main", ok=True, **opts):
        result = self.ask("request", pos=list(pos), part=part, open=opened, **opts)
        self.check(
            result["ok"] is ok,
            "request accepted" if ok else "request rejected",
            pos=pos,
            part=part,
            open=opened,
            goal=result["part"],
        )
        return result["part"]

    def state(self, pos=DRAWER, part="main"):
        return self.inspect(pos, part=part)["part"]

    def match(self, pos=DRAWER, part="main"):
        server = self.state(pos, part)

        def matches(client):
            t = client.get("part", {})
            return t.get("attached") and all(
                t.get(k) == server[k] for k in ("revision", "instance", "open", "phase", "moving")
            )

        client = self.ready(
            lambda: self.inspect(pos, part=part, client=True), matches, f"Client divergence at {pos}/{part}"
        )
        self.check(matches(client), "matching snapshot", pos=pos, part=part, state=server)
        return client["part"]

    def player(self, name, where):
        self.call("player", id=name, pos=where, yaw=180)
        self.actors.append(name)

    def use(self, name, pos, point=None, *, action="use"):
        kwargs = {"point": point} if point else {}
        return self.ask(action, pos=list(pos), id=name, **kwargs)

    def click(self, name, pos, face="south"):
        return self.call("act", id=name, action="interact", pos=list(pos), face=face)

    def motion(self):
        before = self.ask("metrics")["events"].get("opened", 0)
        initial = self.match()
        instance = initial["instance"]
        self.check(instance > 0, "placement reaches watching player before first input")
        self.ask("seed", pos=list(DRAWER), item="minecraft:diamond", count=3, title="Hidden parcel")
        self.check("diamond" not in self.inspect(DRAWER)["public"], "closed storage privacy")
        self.put(BARRIER, "minecraft:stone")
        self.command(DRAWER, True, ok=False)
        self.put(BARRIER, "minecraft:air")
        start = self.ask("metrics")["gameTime"]
        first = self.command(DRAWER, True)
        self.command(DRAWER, True, ok=False, instance=instance, revision=0)
        self.check(first["due"] == start + 8 and first["phase"] == 0, "initial deadline")
        self.step(3)
        t = self.inspect(DRAWER, socket="grip_main")
        self.check(
            math.isclose(t["socket"][2], 18.53125, abs_tol=1e-5),
            "smoothstep grip trajectory",
            point=t["socket"],
        )
        self.match()
        self.snap("slide", [1.4, 1.52, 2.2], [0, 0.55, 0.3])
        reverse = self.command(DRAWER, False)
        self.check(reverse["phase"] == 3 and reverse["due"] == start + 6, "reverse reschedules earlier")
        self.step()
        again = self.command(DRAWER, True)
        self.check(
            again["phase"] == 2 and again["due"] == start + 10 and again["revision"] == 3,
            "continuous re-reversal",
        )
        for tick in (6, 8):
            self.step(2)
            progress = self.match()
            self.check(
                progress["moving"] and not progress["present"] and self.ask("metrics")["queue"] == 1,
                "expired deadline cannot reveal loot",
                tick=tick,
            )
        self.step(2)
        final = self.match()
        result = self.inspect(DRAWER)
        self.check(final["display"] and final["phase"] == 8 and result["queue"] == 0, "settled open")
        self.check(
            "diamond" in result["public"] and "Hidden parcel" not in result["public"],
            "open display contains no item components",
        )
        self.check(self.ask("metrics")["events"].get("opened", 0) == before + 1, "one completion")
        self.snap("reward", [0.27, 2.14, 0.87], [0, 0.45, 0.62], 39)
        self.command(DRAWER, False)
        self.check(
            not self.match()["display"] and "diamond" not in self.inspect(DRAWER)["public"],
            "permission and display revoked on close",
        )
        self.step(8)
        self.match()

    def race(self):
        # Both fake players submit separately captured, real server-side ray hits from the same revision.
        self.player(FIRST, [-0.5, 0, 2.8])
        self.player(SECOND, [0.5, 0, 2.8])
        for name in PLAYERS:
            hit = self.use(name, DRAWER, [8, 8, 16], action="prepare")
            self.check(hit["ok"] and hit["region"] == "handle_main", "handle ray", actor=name)
        for name in PLAYERS:
            self.check(
                self.use(name, DRAWER, action="submit")["ok"] == (name == FIRST),
                "two simultaneous open intents",
                actor=name,
            )
        self.step(8)
        for name, x in zip(PLAYERS, (-0.5, 0.5)):
            self.call("move", id=name, pos=[x, 0, 0.83])
            hit = self.use(name, DRAWER, [8, 4.4, 18.75], action="prepare")
            self.check(hit["ok"] and hit["region"] == "take_main", "cross-cell pocket ray", actor=name)
        a, b = [self.use(n, DRAWER, action="submit")["ok"] for n in PLAYERS]
        first, second = [self.inspect(DRAWER, id=n) for n in PLAYERS]
        self.check(
            a
            and not b
            and first["heldCount"] == 3
            and first["heldName"] == "Hidden parcel"
            and not first["count"]
            and not second["heldCount"],
            "one winner, component data intact",
        )
        self.check(self.use(FIRST, DRAWER, [8, 4.4, 18.75])["ok"], "deposit whole stack")
        self.ask("fill", id=SECOND, item="minecraft:stone", count=64)
        denied = self.use(SECOND, DRAWER, [8, 4.4, 18.75])
        self.check(
            not denied["ok"] and denied["region"] == "take_main" and self.inspect(DRAWER)["count"] == 3,
            "full inventory never consumes a stack",
        )
        self.ask("fill", id=SECOND, item="minecraft:air")
        self.check(self.use(SECOND, DRAWER, [8, 4.4, 18.75])["ok"], "retry after freeing capacity")
        self.call("move", id=SECOND, pos=[1.5, 0, 2.5])
        old = self.command(DRAWER, False)
        self.step(2)
        self.put(DRAWER, "minecraft:air")
        self.put(DRAWER, "walnut_drawer")
        self.step()
        replacement = self.match()
        self.check(
            replacement["instance"] != old["instance"] and self.ask("metrics")["queue"] == 0,
            "replacement cancels motion",
        )
        self.command(DRAWER, True, instance=old["instance"], revision=0, ok=False)
        self.step(8)
        self.check(not self.state()["open"], "stale input cannot operate a replacement")

    def mechanisms(self):
        self.command(TWIN, True, part="upper")
        self.step(2)
        self.command(TWIN, True, part="lower")
        self.check(self.ask("metrics")["queue"] == 2, "independent deadlines")
        self.step(6)
        a = self.match(TWIN, "upper")
        b = self.match(TWIN, "lower")
        self.check(not a["moving"] and b["moving"] and b["phase"] == 6, "upper settled while lower is moving")
        self.step(2)
        self.check(not self.match(TWIN, "lower")["moving"], "lower settled")
        self.call("move", id=FIRST, pos=[-1, 0, 2.8])
        self.check(self.use(FIRST, CASE, [8, 8, 16])["ok"], "hinged handle beside another cabinet")
        self.step(10)
        door = self.inspect(CASE, socket="pull")
        self.check(
            door["socket"][2] > 24 and self.state(CASE)["open"], "rotated door socket", point=door["socket"]
        )
        self.snap("hinge", [0.39, 1.82, 2.05], [-1, 0.47, 0.4], 38)
        use = self.use(FIRST, CASE, [8, 9, 10])
        self.check(
            use["region"] == "inside" and use["ok"] and self.inspect(CASE, id=FIRST)["menuRows"] == 2,
            "open inner menu",
            hit=use,
        )
        self.command(CASE, False)
        self.check(self.inspect(CASE, id=FIRST)["menuRows"] == 0, "close invalidates existing viewers")
        self.step(10)
        self.ask("seed", pos=list(CASE), item="minecraft:gold_ingot", count=2)
        self.put(CASE, "minecraft:air")
        self.step()
        drops = self.call("entity", type="minecraft:item")["count"]
        self.check(drops == 1, "breaking storage spills one stack exactly once", drops=drops)

    def fixtures(self):
        self.call("move", id=FIRST, pos=[3, 0, 2.8])
        self.call("move", id=SECOND, pos=[4, 0, 2.8])
        self.put(CEILING, "minecraft:stone")
        self.check(not self.click(FIRST, CHAIR)["passenger"], "blocked headroom")
        self.put(CEILING, "minecraft:air")
        self.check(
            self.click(FIRST, CHAIR)["passenger"] and not self.click(SECOND, CHAIR)["passenger"],
            "one occupant per seat",
        )
        self.step(2)
        self.call("move", id=SECOND, pos=[6.5, 0, 2.8])
        self.snap("seated", [5.12, 1.75, 3.8], [3.45, 0.88, 0], 34)
        self.call("move", id=SECOND, pos=[4, 0, 2.8])
        self.ask("stand", id=FIRST)
        self.step(4)
        self.check(self.state(CHAIR)["phase"] == 4, "stand triggers pulse")
        self.step(4)
        seated = self.call("entity", type=self.pack.ns + ":prop_seat")["count"]
        self.check(
            not seated and not self.state(CHAIR)["moving"] and self.state(CHAIR)["phase"] == 0,
            "safe dismount and cleanup",
        )
        self.check(self.block(DISH)["properties"].get("bites") == "0", "plate survives on tea cabinet")
        for i in range(1, 6):
            self.click(SECOND, DISH, "up")
            self.check(self.block(DISH)["properties"]["bites"] == str(min(i, 4)), "portion count", click=i)
        self.click(SECOND, LAMP)
        self.check(self.block(LAMP)["properties"]["lit"] == "false", "lamp toggle")
        for value in ("mint", "clear", "rose"):
            self.click(SECOND, PRISM)
            self.check(self.block(PRISM)["properties"]["cut"] == value, "enum cycle", value=value)
        self.click(SECOND, TEA)
        self.check(self.inspect(TEA, id=SECOND)["menuRows"] == 3, "static storage access")
        self.ask("menu", id=SECOND)
        self.check(self.click(SECOND, CHAIR)["passenger"], "second player can occupy vacated seat")
        self.put(CHAIR, "minecraft:air")
        self.step(2)
        self.check(not self.call("inspect", id=SECOND)["passenger"], "breaking seat releases passenger")

    def client_input(self):
        # Use the local client for the whole transport path, in addition to scripted server-side contests.
        original = self.status["observerWorld"]
        control = self.call("control", action="state")
        require(control["mode"] == "spectator", "Use the original spectator observer")
        base = self.status["blockOrigin"]
        try:
            self.call(
                "teleport", pos=[base[0] + 0.5, base[1], base[2] + 3.5], yaw=180, pitch=24, anchor=False
            )
            self.call("control", action="mode", mode="survival")
            self.call("camera", mode="first", hud=False)
            self.step(2)
            self.call("input", action="aim", yaw=180, pitch=24)
            self.ready(
                lambda: self.inspect(DRAWER, client=True),
                lambda a: a.get("region") == "handle_main",
                "Local player aim",
            )
            self.call("input", action="click", button="right")
            self.ready(
                lambda: self.state(), lambda s: s["moving"], "First right-click did not open the drawer", 4
            )
            self.step(8)
            self.check(self.match()["open"], "first-click client payload and server ray")
        finally:
            self.call("control", action="mode", mode="spectator")
            self.call("teleport", pos=original, yaw=control["yaw"], pitch=control["pitch"], anchor=False)

    def reload(self):
        self.command(DRAWER, False)
        self.step(3)
        before = self.match()
        self.ask("reload", client=True)
        self.ready(
            lambda: self.ask("pages", client=True),
            lambda a: a["ready"],
            "Resource reload did not complete",
            90,
        )
        after = self.match()
        self.check(before == after, "frozen phase survives resource reload")
        self.step(5)
        settled = self.match()
        self.check(not settled["moving"] and not settled["open"], "settles after resource reload")
        self.snap("restored", [1.8, 2.6, 6.4], [-0.2, 0.55, 0.2], 39)

    def run(self, *, reload=True):
        self.fresh((*BLOCKS, BARRIER, CEILING))
        try:
            for pos, block in BLOCKS.items():
                self.put(pos, block)
            self.step(3)
            self.motion()
            self.race()
            self.mechanisms()
            self.fixtures()
            self.client_input()
            if reload:
                self.reload()
            self.report["metrics"] = self.ask("metrics")
        finally:
            self.clean()
        self.check(
            not self.ask("metrics")["queue"] and not self.ask("pages", client=True)["roots"],
            "all schedules and page references released",
        )

    def save(self):
        self.fresh((DRAWER, CHAIR))
        self.put(DRAWER, BLOCKS[DRAWER])
        self.put(CHAIR, BLOCKS[CHAIR])
        self.step(2)
        actor = self.call("spawn", id=NPC, type="minecraft:villager", pos=[3, 0, 1.4], ai=False)
        self.check(self.ask("sit", id=NPC, pos=list(CHAIR))["ok"], "NPC sits")
        self.ask("seed", pos=list(DRAWER), item="minecraft:emerald", count=6, title="Saved parcel")
        self.command(DRAWER, True)
        self.step(3)
        self.check(self.match()["phase"] == 3, "saved in flight", npc=actor["uuid"])
        self.check(self.call("save")["saved"], "saved session")

    def restore(self):
        require(self.game.meta["reopen"], "Reopen the saved exercise with GameBridge --reopen")
        state = self.inspect(DRAWER)
        self.check(
            state["count"] == 6 and state["item"] == "minecraft:emerald" and self.match()["phase"] == 3,
            "stored stack and phase recovered",
        )
        actor = self.call("inspect", id=NPC)
        self.check(
            actor["passenger"] and actor["vehicle"]["type"] == self.pack.ns + ":prop_seat",
            "occupied seat and NPC survived",
            npc=actor["uuid"],
        )
        self.check(not self.ask("metrics")["events"], "load does not replay hook events")
        self.step(5)
        self.check(
            self.match()["display"] and self.ask("metrics")["events"].get("opened") == 1,
            "exactly one completion after reload",
        )
        self.snap("resident", [4.5, 1.68, 3.38], [3, 0.88, 0], 40)
        self.ask("stand", id=NPC)
        self.step(8)
        self.snap("standing", [4.7, 1.8, 4.22], [3, 0.87, 0.55], 41)
        self.check(not self.call("inspect", id=NPC)["passenger"], "restored NPC dismounts")


def smoke(pack, name, output, *, phase="check", reload=True, timeline=False):
    suite = Acceptance(pack, name)
    suite.setup(output)
    watching = False
    try:
        if timeline:
            suite.call("prop_timeline", plugin=pack.ns, action="start", pos=list(DRAWER))
            watching = True
        if phase == "check":
            suite.run(reload=reload)
        elif phase == "save":
            suite.save()
        elif phase == "restore":
            suite.restore()
        else:
            raise ValueError(f"Unknown smoke phase {phase}")
        if watching:
            data = suite.call("prop_timeline", plugin=pack.ns, action="stop")
            watching = False
            (suite.out / "timeline.json").write_bytes(dump(data))
            suite.report["timeline"] = "timeline.json"
            events = data["events"]
            suite.check(
                not data["dropped"] and not data["active"] and 0 < len(events) <= 64,
                "complete position recording",
                count=len(events),
            )
            if phase == "check":
                kinds = {r["event"] for r in events}
                suite.check(
                    {"enqueue", "cancel", "settle", "slots", "inventory_full", "attach", "detach"} <= kinds,
                    "timeline coverage",
                )
                results = [
                    r["event"]
                    for r in events
                    if r.get("action") == "take" and r["event"] in ("accepted", "denied")
                ]
                suite.check(
                    results == ["accepted", "denied", "denied", "accepted"],
                    "race and retry outcomes",
                    results=results,
                )
                suite.check("Hidden parcel" not in str(events), "no item components in timeline")
        suite.report.update(ok=True, phase=phase)
    except Exception as exc:
        suite.report.update(ok=False, phase=phase, error=str(exc))
        if watching:
            try:
                data = suite.call("prop_timeline", plugin=pack.ns, action="stop")
                (suite.out / "timeline.json").write_bytes(dump(data))
            except (OSError, ValueError, RuntimeError) as trace_error:
                suite.report["timelineError"] = str(trace_error)
        raise
    finally:
        report = suite.out / "report.json"
        report.write_bytes(dump(suite.report))
    return {"ok": True, "checks": len(suite.report["checks"]), "phase": phase, "report": str(report)}
