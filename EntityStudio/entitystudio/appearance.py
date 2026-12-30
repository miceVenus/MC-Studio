"""Projected, visible surface measurements. Never equate raw frame change with flicker."""

from __future__ import annotations

from collections import Counter

from PIL import ImageChops

from .material_audit import light
from .surface import decode, locate


def coverage(rgb, ids, uv, faces, atlas, protect, patch, watch):
    """Collect visible samples by (instance face, face-local UV tile), not screen position."""
    rect = ids.getbbox()
    w, h = ids.size
    image = rgb.load()
    mask = ids.load()
    coords = uv.load()
    pixels = atlas.load()
    bins = {}
    counts = Counter()
    border = protected = 0
    luma = 0
    if rect:
        left, top, right, bottom = rect
        for y in range(top, bottom):
            for x in range(left, right):
                i = decode(mask[x, y])
                if not i:
                    continue
                face = faces[i]
                counts[face["bone"]] += 1
                value = light(image[x, y])
                luma += value
                code = decode(coords[x, y])
                u, v = code & 4095, code >> 12
                a, b, tw, th = face["rect"]
                if not (a <= u < a + tw and b <= v < b + th):
                    border += 1
                    continue
                if protect.active and protect.excluded(face, u, v, pixels[u, v]):
                    protected += 1
                    continue
                key = (i, (u - a) // patch, (v - b) // patch)
                row = bins.get(key)
                if row is None:
                    bins[key] = [value, 1, x, y, u, v]
                else:
                    row[0] += value
                    row[1] += 1
    total = counts.total()
    clipped = bool(rect and (left == 0 or top == 0 or right == w or bottom == h))
    return {
        "bbox": rect,
        "pixels": total,
        "pixelSize": [right - left, bottom - top] if rect else [0, 0],
        "edgeContact": clipped,
        "offscreenOrHidden": not total,
        "seamPixels": border,
        "protectedPixels": protected,
        "meanLuma": round(luma / total, 4) if total else None,
        "watch": {k: sum(counts[b] for b in names) for k, names in watch.items()},
    }, bins


def temporal(previous, current, faces, t):
    if previous is None:
        return {"status": "first", "matched": 0, "mean": None}
    tick, old = previous
    if t - tick > 1:
        return {"status": "gap", "fromTick": tick, "interval": t - tick, "matched": 0, "mean": None}
    values = []
    regions = {}
    for key, row in current.items():
        before = old.get(key)
        if before:
            delta = abs(row[0] / row[1] - before[0] / before[1])
            values.append((delta, key))
            group = regions.setdefault(key[0], [0.0, 0])
            group[0] += delta
            group[1] += 1
    values.sort(reverse=True)
    matched = len(values)
    result = {
        "fromTick": tick,
        "interval": t - tick,
        "matched": matched,
        "lostOrOccluded": len(old) - matched,
        "newOrUnaligned": len(current) - matched,
        "status": "sampled" if matched else "insufficient",
        "mean": round(sum(v for v, _ in values) / matched, 5) if matched else None,
        "p95": round(values[matched // 20][0], 4) if matched else None,
    }
    if matched:
        materials = {}
        for face_id, (total, n) in regions.items():
            row = materials.setdefault(faces[face_id]["material"], [0.0, 0])
            row[0] += total
            row[1] += n
        result["materials"] = {
            name: {"patches": n, "mean": round(total / n, 5)} for name, (total, n) in materials.items()
        }
        delta, key = values[0]
        _, _, x, y, u, v = current[key]
        result["peak"] = {
            "delta": round(delta, 4),
            "pixel": [x, y],
            "previousPixel": old[key][2:4],
            "faceId": key[0],
            **locate(faces[key[0]], u, v),
        }
        result["topFaces"] = [
            {
                "faceId": i,
                "bone": faces[i]["bone"],
                "material": faces[i]["material"],
                "mean": round(row[0] / row[1], 4),
                "patches": row[1],
            }
            for i, row in sorted(regions.items(), key=lambda r: -r[1][0])[:5]
        ]
    return result


def difference(a, b, path):
    diff = ImageChops.difference(a, b)
    diff.save(path)
    h = diff.histogram()
    changed = 0
    # Count nonzero RGB even when a one-channel difference rounds to zero luma.
    if diff.getbbox():
        r, g, blue = diff.split()
        changed = diff.width * diff.height - ImageChops.lighter(ImageChops.lighter(r, g), blue).histogram()[0]
    return {
        "image": path.name,
        "pixels": changed,
        "meanRGB": round(sum((i % 256) * n for i, n in enumerate(h)) / sum(h), 7),
        "maxChannel": max(hi for _, hi in diff.getextrema()),
    }


def compare(a, b, baseline):
    """Only compare matched surfaces; preserve both directions and noise-floor ties."""
    x, y = a["temporal"], b["temporal"]
    if not x["matched"] or x["matched"] != y["matched"] or baseline is None:
        return {"status": "insufficient"}
    delta = round(y["mean"] - x["mean"], 5)
    materials = {k: round(y["materials"][k]["mean"] - m["mean"], 5) for k, m in x["materials"].items()}
    return {
        "change": delta,
        "noiseBound": baseline,
        "materials": materials,
        "status": "B_higher" if delta > baseline else "B_lower" if delta < -baseline else "within_noise",
    }


def summarize(rows):
    group = {}
    highlights = []
    material_totals = {}
    for row in rows:
        key = (row["clip"], row["distance"])
        summary = group.setdefault(
            key,
            {
                "clip": key[0],
                "distance": key[1],
                "counts": Counter(),
                "samples": 0,
                "lostOrOccluded": 0,
                "newOrUnaligned": 0,
                "crop": 0,
                "missingWatch": Counter(),
            },
        )
        verdict = row.get("comparison", {}).get("status", "A_only")
        summary["counts"][verdict] += 1
        a = row["versions"]["A"]
        for mat, delta in row.get("comparison", {}).get("materials", {}).items():
            info = material_totals.setdefault(
                (*key, mat),
                {
                    "clip": key[0],
                    "distance": key[1],
                    "material": mat,
                    "sum": 0.0,
                    "patches": 0,
                    "higher": 0,
                    "lower": 0,
                },
            )
            n = a["temporal"]["materials"][mat]["patches"]
            bound = row["comparison"]["noiseBound"]
            info["sum"] += delta * n
            info["patches"] += n
            info["higher"] += int(delta > bound)
            info["lower"] += int(delta < -bound)
        summary["crop"] += int(a["coverage"]["cropped"])
        summary["missingWatch"].update(k for k, v in a["coverage"]["watch"].items() if v == 0)
        summary["samples"] += a["temporal"]["matched"]
        for field in ("lostOrOccluded", "newOrUnaligned"):
            summary[field] += a["temporal"].get(field, 0)
        severity = max(v["temporal"].get("p95") or 0 for v in row["versions"].values())
        change = row.get("comparison", {}).get("change")
        if change is not None:
            summary.setdefault("changes", []).append(change)
        if severity or change or a["coverage"]["cropped"] or 0 in a["coverage"]["watch"].values():
            highlights.append(
                {
                    "clip": key[0],
                    "tick": row["tick"],
                    "distance": key[1],
                    "p95": severity,
                    "change": change,
                    "status": verdict,
                    "sheet": row["sheet"],
                }
            )
    for s in group.values():
        changes = s.pop("changes", [])
        s["meanChange"] = round(sum(changes) / len(changes), 5) if changes else None
    highlights.sort(key=lambda x: (x["distance"] not in (15, 30), -x["p95"]))
    worse = sorted((h for h in highlights if h["status"] == "B_higher"), key=lambda h: -h["change"])
    better = sorted((h for h in highlights if h["status"] == "B_lower"), key=lambda h: h["change"])
    for info in material_totals.values():
        info["meanChange"] = round(info.pop("sum") / info["patches"], 5)
    ranking = sorted(material_totals.values(), key=lambda r: -abs(r["meanChange"]))
    return {
        "byClip": list(group.values()),
        "byMaterial": ranking,
        "priority": highlights[:8],
        "B_higher": worse[:5],
        "B_lower": better[:5],
    }
