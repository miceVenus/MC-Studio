"""Build a versioned example, keeping the runner free of encounter-specific values."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scenarios"


def generate():
    def load(name):
        return json.loads((ROOT / name).read_bytes())

    original = load("crystal_crab.json")
    tide = load("entity_timeline.json")

    def crab(name):
        return deepcopy(next(x for x in original["cases"] if x["id"] == name))

    policy = {
        "fullCast": True,
        "timing": "frozen",
        "serverToleranceTicks": 0,
        "positionToleranceBlocks": 0.002,
        "requireStop": True,
        "captureLimit": 32,
    }
    heavy = deepcopy(tide["cases"][0])
    heavy.update(
        id="BT-A", title="重击 · 预警、扣血与独立爆点", ticks=52, presentation=policy
    )
    heavy["frames"] += [48, 52]
    heavy["expect"] += [
        {
            "event": "timeline",
            "where": {"cue.id": "fx_impact", "cue.action": "reef/impact"},
            "at": 24,
            "count": 1,
        },
        {
            "event": "timeline",
            "where": {"cue.id": "sound_strike", "cue.action": "reef/strike"},
            "at": 24,
            "count": 1,
        },
        {
            "event": "timeline",
            "where": {"cue.id": "damage", "cue.track": "combat"},
            "at": 24,
            "count": 1,
        },
    ]
    stages = crab("CRAB-27")
    stages.update(
        id="BT-B",
        title="两次施法 · 原第 16 刻变为实际第 12 刻",
        presentation=policy,
        ticks=80,
    )
    # Check the cooldown immediately at the end of the action and observe the final effect's own lifetime.
    for rule in stages["expect"]:
        if rule.get("path") == "final.crab.state.cooldown":
            rule["path"] = "frames.70.server.crab.state.cooldown"
    stages["frames"].extend([56, 80])
    stages["frames"].sort()
    stages["expect"] += [
        {
            "event": "timeline",
            "at": 16,
            "where": {"cast": 1, "stage": 1, "frame": 16, "cue.id": "fx_impact"},
            "count": 1,
        },
        {
            "event": "timeline",
            "at": 52,
            "where": {
                "cast": 2,
                "stage": 2,
                "frame": 12,
                "cue.tick": 16,
                "cue.id": "fx_impact",
            },
            "count": 1,
        },
        {
            "event": "timeline",
            "at": 56,
            "where": {"cast": 2, "cue.id": "fx_impact"},
            "count": 0,
        },
        {"event": "timeline", "where": {"cue.id": "fx_impact"}, "count": 2},
    ]
    duo = {
        "id": "BT-C",
        "title": "并发 · 中断左侧施法，重发右侧表现消息",
        "style": "flat",
        "ticks": 54,
        "presentation": {
            **policy,
            "replay": {
                "at": 25,
                "actor": "east",
                "cast": 1,
                "clip": "tidal_crush",
                "cueId": "fx_impact",
            },
        },
        "camera": {"pos": [-1, 6, 14], "look": [0, 1.6, 1.5], "fov": 43, "frames": 12},
        "setup": [
            {"op": "player", "id": "Pearl", "pos": [-3.6, 0, 3.65], "yaw": 180},
            {"op": "player", "id": "Diver", "pos": [3.6, 0, 3.65], "yaw": 180},
            {"op": "step", "ticks": 62},
            *[
                {
                    "op": "spawn",
                    "id": name,
                    "type": "entitystudio:crystal_crab",
                    "ai": False,
                    "pos": [x, 0, 0],
                }
                for name, x in (("west", -3.6), ("east", 3.6))
            ],
            {"op": "step", "ticks": 3},
        ],
        "timeline": [
            *[
                {
                    "at": 0,
                    "op": "plugin",
                    "plugin": "entitystudio",
                    "id": name,
                    "action": "cast",
                    "target": target,
                    "clip": "tidal_crush",
                }
                for name, target in (("west", "Pearl"), ("east", "Diver"))
            ],
            {"at": 17, "op": "remove", "id": "west"},
        ],
        "frames": [0, 8, 16, 18, 23, 24, 25, 28, 40, 50, 54],
        "expect": [
            {"event": "warning", "at": 16, "count": 2},
            {
                "event": "skill.cancel",
                "actor": "west",
                "at": 17,
                "where": {"reason": "removed", "cast": 1},
                "count": 1,
            },
            {"event": "settled", "actor": "west", "count": 0},
            {"event": "settled", "actor": "east", "count": 1},
            {
                "event": "timeline",
                "actor": "west",
                "where": {"cue.id": "fx_impact"},
                "count": 0,
            },
            {
                "event": "timeline",
                "actor": "east",
                "where": {"cue.id": "fx_impact"},
                "count": 1,
            },
            {"event": "damage", "actor": "Diver", "at": 24, "count": 1},
            {"event": "damage", "count": 1},
            {"path": "final.Pearl.hp", "eq": 20},
            {"path": "final.Diver.hp", "eq": 12},
            {"sync": "west", "ticks": [0, 8, 16]},
            {"sync": "east", "ticks": [0, 8, 16, 18, 23, 24, 28]},
        ],
    }
    fixtures = tide["fixtures"]
    cases = [heavy, stages, duo]
    for i, origin in enumerate(([-3, -1, -3], [3, -1, -8])):
        id = "BT-D" if i == 0 else "BT-D-MOVED"
        anchor = "$result.stage.markers.guardian.at"

        def off(v, base=anchor):
            return {"$point": base, "offset": v}

        expected = [origin[0] + 3, origin[1] + 1, origin[2] + 3]
        test = crab("CRAB-15")
        test.update(id=id, title="双人祭坛 · " + ("平移后" if i else "原位置"))
        test["setup"][0]["pos"] = origin
        for step in test["setup"]:
            if step["op"] == "player":
                step["pos"] = off(step["pos"])
        for key in ("pos", "look"):
            test["camera"][key] = off(test["camera"][key])
        name = "moved" if i else "original"
        fixtures[name] = test["setup"]
        test["setup"] = [name]
        for action in test["timeline"]:
            if action["op"] == "list":
                action["type"] = "$result.stage.markers.guardian.data.entity"
        test["expect"] += [
            {"path": "result.stage.markers.guardian.at", "eq": expected},
            {"path": "result.stage.markers.offering.at", "eq": off([0, -1, 0])},
            {
                "path": "result.stage.resolved.guardian.feet",
                "eq": [expected[0] + 0.5, 208 + expected[1], expected[2] + 0.5],
            },
            {"path": "result.stage.markers.guardian.world", "eq": [3, 1, 3]},
            {"path": "result.one.entities.0.pos", "eq": anchor},
        ]
        cases.append(test)
    for case in tide["cases"][1:4]:
        c = deepcopy(case)
        c.update(id="BT-" + c["id"], ticks=52, presentation=policy)
        c["frames"] = sorted(set(c["frames"] + [0, 8, 16, 23, 24, 28, 40, 52]))
        cases.append(c)
    passive = deepcopy(tide["cases"][4])
    passive.update(id="BT-TIDE-05", presentation={"expectNoAttack": True})
    cases.append(passive)
    return {
        "format": "battlestudio/1",
        "id": "handoff",
        "title": "水晶螃蟹 · 战斗与客户端联合验收",
        "camera": tide["camera"],
        "fixtures": fixtures,
        "cases": cases,
    }


def continuous():
    doc = generate()
    case = doc["cases"][0]
    case.update(
        id="BT-LIVE", title="连续运行 · 本机客户端接收与首绘延迟", ticks=56, frames=[56]
    )
    case["presentation"] = {**case["presentation"], "timing": "network"}
    case["expect"] = [
        r
        for r in case["expect"]
        if "sync" not in r and not r.get("path", "").startswith("frames.")
    ]
    case["expect"].append({"path": "final.Diver.hp", "eq": 12})
    doc.update(
        id="handoff_live",
        title="水晶螃蟹 · 内置服务器连续观测",
        cases=[case],
        fixtures={k: v for k, v in doc["fixtures"].items() if k in case["setup"]},
    )
    return doc


if __name__ == "__main__":
    for name, suite in [("handoff", generate()), ("handoff_live", continuous())]:
        (ROOT / (name + ".json")).write_text(
            json.dumps(suite, ensure_ascii=False, indent=2) + "\n", "utf8"
        )
