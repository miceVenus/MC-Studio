"""Named, independent gameplay snapshots of a single immutable map."""

from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
from html import escape
from pathlib import Path

from .cache import CompileCache
from .common import StudioError, items, keys, mapping, require, save
from .compiler import Cell, name
from .level import LevelView, _Overlay
from .markers import digest
from .route_view import page
from .routes import OPTIONS, audit_routes
from .state import parse, pos, within
from .volume import Space
from .web_io import publish

FORMAT = "blockstudio.states/1"
REPORT = "blockstudio.states-report/1"


class _StateView(Space):
    """Share the map, use a private write set, and expose the palette to collision checks."""

    def __init__(self, base, state, world, strict):
        self.base = base
        self.size, self.origin, self.id = base.size, base.origin, base.id
        self.catalog, self.markers, self.source = base.catalog, base.markers, base.source
        self.appearance = getattr(base, "appearance", base.source.get("appearance", {}))
        self.grid = _Overlay(base.grid)
        self.project_revision = digest([base.project_revision, state, world])
        self.skipped = 0
        patches = items(state.get("patches", []))
        require(len(patches) <= 1048576, "Use a layer for large patches", "limit")
        visited = set()
        for i, patch in enumerate(patches):
            keys(patch, "at block if_block", "at block")
            p = pos(patch["at"])
            p = base.local(p) if world else p
            require(within(p, base.size), "Patch is outside the map", "out_of_bounds", world=base.world(p))
            require(p not in visited, "Duplicate patch coordinate", "duplicate_patch", world=base.world(p))
            visited.add(p)
            require(isinstance(patch["block"], str), "Expected a block state", world=base.world(p))
            block = parse(patch["block"])
            if strict or getattr(base, "strict", False):
                require(
                    self.catalog.blocks and self.catalog.check(block),
                    "Unknown patch state",
                    "unverified_state",
                    block=str(block),
                    world=base.world(p),
                )
            if "if_block" in patch:
                require(isinstance(patch["if_block"], str), "Expected a block state", world=base.world(p))
                old = base.grid.get(p)
                test = parse(patch["if_block"])
                if old.state != test if old else not test.air:
                    self.skipped += 1
                    continue
            self.grid.cells[p] = Cell(block, "state/" + state["id"], node=f"state/{state['id']}/patches/{i}")

    def states(self):
        old = (
            self.base.states() if hasattr(self.base, "states") else (c.state for c in self.base.grid.values())
        )
        return sorted(set(old) | {c.state for c in self.grid.cells.values()}, key=str)


def _layers(scene, toggles, cache):
    mapping(toggles)
    if not toggles:
        return scene
    require(isinstance(scene, LevelView), "Layer switches require a layered level", "layer_source")
    source = scene.source.context(deepcopy(dict(scene.source)))
    source.pop("base", None)  # Use the exact in-memory base, even when the input referenced a file.
    index = {r["uid"]: r for r in source["layers"]}
    for uid, enabled in toggles.items():
        require(uid in index, "Missing layer", "unknown_layer", layer=uid)
        require(type(enabled) is bool, "Expected a boolean layer switch", layer=uid)
        index[uid]["enabled"] = enabled
    return LevelView(source, scene.base, scene.catalog, scene.strict, cache)


def _setting(value, names, field):
    if not isinstance(value, dict):
        return dict.fromkeys(names, value)
    unknown = set(value) - set(names) - {"*"}
    require(not unknown, "Unknown state in route " + field, "unknown_state", states=sorted(unknown))
    require(
        "*" in value or all(k in value for k in names),
        "Specify every state or a * default",
        "missing_state",
        field=field,
    )
    return {k: value.get(k, value.get("*")) for k in names}


def _expect(row, expected, permission):
    if expected == "open":
        passed = row["passed"]
    elif expected == "closed":
        passed = not row["reachable"] and row["reason"] == "disconnected"
    else:
        passed = True
    result = {**row, "expected": expected, "permission": permission, "passed": passed}
    if expected != "open":
        result["alerts"] = (
            []
            if passed
            else [{"code": "unexpected_access" if row["reachable"] else row["reason"], "severity": "error"}]
        )
    if row.get("reason") == "budget":
        result["result"] = "inconclusive"
    elif row["reachable"]:
        result["result"] = "open"
    elif row.get("reason") == "disconnected":
        result["result"] = "closed"
    else:
        result["result"] = "invalid"
    return result


def audit_states(scene, spec, *, output=None, strict=False):
    """Run a route matrix. Expectations are open, closed or record. Permission labels never affect movement."""
    keys(spec, "format states routes space " + OPTIONS, "states routes")
    require(spec.get("format", FORMAT) == FORMAT, "Expected " + FORMAT, "version")
    states = items(spec["states"])
    require(1 <= len(states) <= 64, "Expected 1 to 64 states", "limit")
    ids = [name(mapping(state).get("id")) for state in states]
    require(len(ids) == len(set(ids)), "Duplicate state ID", "duplicate_id")
    suite = {k: v for k, v in spec.items() if k not in ("format", "states", "routes")}
    suite.setdefault("space", "world")
    routes = []
    metadata = []
    for raw in items(spec["routes"]):
        row = dict(mapping(raw))
        expect = _setting(row.pop("expect", "open"), ids, "expect")
        label = _setting(row.pop("permission", None), ids, "permission")
        require(
            all(x in ("open", "closed", "record") for x in expect.values()),
            "Expected open, closed or record",
            "expectation",
            route=row.get("id"),
        )
        require(
            all(x is None or isinstance(x, str) for x in label.values()),
            "Permission must be a text annotation",
        )
        routes.append(row)
        metadata.append((expect, label))
    suite["routes"] = routes
    cache = CompileCache()
    previous = {}
    results = []
    with publish(output) if output is not None else nullcontext() as stage:
        for i, state in enumerate(states):
            uid = state["id"]
            try:
                keys(state, "id layers patches compare_to", "id")
                ref = state.get("compare_to", ids[0] if i else None)
                require(
                    ref is None or isinstance(ref, str) and ref in previous,
                    "Compare to an earlier state",
                    "unknown_state",
                    compare_to=ref,
                )
                view = _StateView(
                    _layers(scene, state.get("layers", {}), cache), state, suite["space"] == "world", strict
                )
                raw = audit_routes(view, suite, baseline=previous.get(ref))
                previous[uid] = raw
                rows = [_expect(r, e[uid], p[uid]) for r, (e, p) in zip(raw["routes"], metadata, strict=True)]
                failures = sum(not r["passed"] for r in rows)
                result = {
                    **raw,
                    "id": uid,
                    "compare_to": ref,
                    "routes": rows,
                    "passed": not failures,
                    "failures": failures,
                    "warnings": sum(a["severity"] == "warning" for r in rows for a in r["alerts"]),
                    "patches": len(view.grid.cells),
                    "skipped": view.skipped,
                    "layers": state.get("layers", {}),
                }
                result.pop("format")
                result["navigation_revision"] = result.pop("revision")
                results.append(result)
                if stage:
                    save(stage / f"state-{i + 1}.html", page(view, result))
            except StudioError as exc:
                exc.details.setdefault("state_id", uid)
                exc.at = f"states[{i}]" + ("." + exc.at if exc.at else "")
                raise
        failures = sum(s["failures"] for s in results)
        report = {
            "format": REPORT,
            "source": {"id": scene.id, "revision": scene.project_revision},
            "states": results,
            "space": "world",
            "passed": not failures,
            "failures": failures,
            "checks": len(states) * len(routes),
            "permissions_evaluated": False,
            "request_revision": digest(spec),
        }
        report["revision"] = digest(report)
        if stage:
            save(stage / "states.json", report)
            save(stage / "index.html", _index(report))
    if output is not None:
        report["files"] = {
            "viewer": str(Path(output) / "index.html"),
            "report": str(Path(output) / "states.json"),
        }
    return report


def _index(report):
    states = report["states"]
    header = "".join(
        f'<th><a href="state-{i + 1}.html">{escape(s["id"])} ↗</a></th>' for i, s in enumerate(states)
    )
    lines = []
    for row in zip(*(s["routes"] for s in states), strict=True):
        cells = []
        for r in row:
            actual = {
                "open": str(r.get("steps", "")) + " 步",
                "closed": "断开",
                "inconclusive": "搜索超限",
                "invalid": "端点无效",
            }[r["result"]]
            expected = {"open": "必须通", "closed": "必须断", "record": "只记录"}[r["expected"]]
            style = "fail" if not r["passed"] else "note" if r["expected"] == "record" else "pass"
            detail = expected + (" · " + escape(r["permission"]) if r["permission"] else "")
            point = r.get("change", {}).get("first_break")
            if point:
                detail += "<br>" + escape(point["reason"]) + " · " + escape(str(point["world"]))
            cells.append(f'<td class="{style}"><b>{actual}</b><br><small>{detail}</small></td>')
        lines.append("<tr><th>" + escape(row[0]["title"]) + "</th>" + "".join(cells) + "</tr>")
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>BlockStudio · 机关状态检查</title><style>
body{{background:#0e1928;color:#e9eff7;font:16px/1.65 system-ui,sans-serif;margin:5vw}}small,p{{color:#afc4db}}
h1{{font-size:clamp(22px,4vw,36px);margin:.4em 0}}section{{overflow:auto}}table{{width:100%;border-collapse:collapse;background:#152439}}
td,th{{text-align:left;border:1px solid #30435b;padding:15px 20px;min-width:125px}}th{{background:#1c3047}}
a,.pass b{{color:#65e2ba}}.fail b{{color:#ff918e}}.fail{{background:#462431}}.note b{{color:#ffcc7e}}
</style><small>BLOCKSTUDIO　/　{escape(report["source"]["id"])}</small>
<h1>机关状态与路线</h1><p>共 {report["checks"]} 项，{report["failures"]} 项未通过。点击状态名查看路线和剖面。</p>
<section><table><thead><tr><th>路线</th>{header}</tr></thead><tbody>{"".join(lines)}</tbody></table></section>
<p>表格仅检查空间通行。权限为备注，未执行机关逻辑。断点使用世界坐标。</p></html>"""
