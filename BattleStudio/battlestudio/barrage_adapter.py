"""Explicit, opt-in Python adapter for the shared MC Studio component registry."""

from copy import deepcopy

from .ballistics import require
from .barrage import Plan
from .replay import canonical, sha

COMPONENT = "battlestudio:barrage@1.0.0"


def schedule(trial):
    # Compilation also exercises dynamic split and bounce budgets before export.
    trial.finish()
    e = trial.t
    f = trial.at(trial.t["lock"])
    return dict(
        format="battlestudio.schedule/1",
        unit="tick",
        interval="[start,end)",
        skill=trial.r["skill"],
        instance=trial.r["instance"],
        seed=trial.r["seed"],
        revision=trial.plan.revision,
        case=trial.key,
        variant=trial.variant,
        events=e,
        ray=f["ray"],
        warning=[e["focus"], e["fire"]],
        damage=[e["fire"], e["end"]],
        eligibleAgain=e["reset"],
        fade=[e["end"], e["fadeEnd"]],
        transition=e["transition"],
        plannedWarning=e["fire"] - e["focus"],
        launches=trial.pool.launches,
        recipe={
            k: trial.r[k]
            for k in ("emission", "range", "laserInflation", "shardInflation", "debounce", "visual", "motion")
            if k in trial.r
        },
        limits=trial.plan.limits,
        walls=trial.geometry,
        moves=trial.moves,
        player=trial.plan.player,
    )


def source(trial):
    """Materialize a joint track. Only the enclosing event map owns the timings."""
    suite = deepcopy(trial.plan.suite)
    suite["cases"] = [deepcopy(trial.case)]
    r = suite["barrage"]
    definitions = r.pop("events")
    defs = {**definitions, "battleStart": 0, "battleStop": trial.case["ticks"]}
    declaration = dict(
        id=COMPONENT.split("@")[0],
        version=COMPONENT.split("@")[1],
        schema=dict(type="object", properties={}),
        sockets=[],
        dependencies=[],
        outputs=["ray", "laser", "shards", "player"],
        preview=["wire"],
        export=["schedule"],
    )
    track = dict(
        id="attack",
        lane="battle",
        start="battleStart",
        end="battleStop",
        component=COMPONENT,
        bindings={k: k for k in definitions},
        data=dict(suite=suite, variant=trial.variant),
    )
    return dict(
        format="mcstudio.combat/1",
        id=r.pop("skill"),
        owner="battle",
        instance=r.pop("instance"),
        seed=r.pop("seed"),
        events=defs,
        components=[declaration],
        tracks=[track],
    )


def adapters(instance=None, seed=None):
    """Pass the returned map explicitly to Session(..., adapters=...). No input can load code."""
    from mcstudio.combat.components import Adapter

    cache = {}

    def trial_for(track, *, cast):
        data = track["data"]
        for key, pin in (("seed", seed), ("instance", instance)):
            if pin is not None:
                require(cast[key] == pin, "/" + key, cast[key], pin)
        token = (
            cast["revision"],
            track["id"],
            track["startTick"],
            track["endTick"],
            sha(canonical(data)),
            tuple(sorted(track["timing"].items())),
        )
        if token not in cache:
            suite = deepcopy(data["suite"])
            suite["barrage"].update(
                events=track["timing"], skill=cast["skill"], instance=cast["instance"], seed=cast["seed"]
            )
            plan = Plan(suite)
            key = suite["cases"][0]["id"]
            trial = plan.trial(key, data["variant"])
            require(
                track["startTick"] == 0 and track["endTick"] == trial.case["ticks"],
                "/track",
                track["id"],
                "full cast interval",
            )
            if len(cache) >= 16:
                cache.pop(next(iter(cache)))
            cache[token] = trial
        return cache[token]

    def sample(context, state):
        trial = trial_for(context["track"], cast=context)
        frame = trial.at(context["tick"])
        lines = [
            dict(points=[list(s["start"]), list(s["end"])], color="#39c7da")
            for shot in frame["shards"]
            for s in shot["segments"]
        ]
        if frame["ray"]["locked"] and context["tick"] < trial.t["fadeEnd"]:
            lines.append(
                dict(
                    points=[list(trial.origin), list(frame["laser"]["endpoint"])],
                    color="#f56047" if frame["laser"]["active"] else "#e9bc60",
                )
            )
        return dict(
            frame,
            guides=lines,
            guideBoxes=[list(frame["player"]["box"]), *[list(w["box"]) for w in frame["walls"]]],
        )

    def export(track, target, *, cast):
        return schedule(trial_for(track, cast=cast))

    return {COMPONENT: Adapter(sample=sample, export=export, validate=trial_for, contextual=True)}
