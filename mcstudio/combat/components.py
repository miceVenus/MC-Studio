"""Project-local data recipes and explicitly trusted Python adapters. Never import from a scene."""

import re
from copy import deepcopy
from dataclasses import dataclass
from typing import Callable

from studio_common.project import encode
from studio_common.tool_help import argument_error

from .clock import Problem, check, fields, name


@dataclass(frozen=True)
class Adapter:
    """Pure sample(context, state) and export(track, target), optional integer advance(context, state)."""

    sample: Callable
    export: Callable
    advance: Callable | None = None
    validate: Callable | None = None
    # Opt-in keywords preserve the original validate(track) and export(track, target) API.
    contextual: bool = False
    # Each input maps a field in track.data to the required upstream outputs.
    inputs: dict | None = None


def reference(value, path):
    check(isinstance(value, str) and "@" in value, path, "namespace:name@version", value)
    ident, version = value.rsplit("@", 1)
    name(ident, path, qualified=True)
    check(re.fullmatch(r"\d+\.\d+\.\d+", version), path, "exact major.minor.patch version", version)
    return value


def _schema(schema, path):
    fields(schema, path, ("type", "properties"), ("required", "additionalProperties"))
    check(
        schema["type"] == "object" and schema.get("additionalProperties", False) is False,
        path,
        "closed parameter object",
        schema,
    )
    props = schema["properties"]
    check(isinstance(props, dict), path + "/properties", "parameter map", props)
    for key, spec in props.items():
        here = f"{path}/properties/{key}"
        name(key, here)
        fields(spec, here, ("type", "unit"), ("default", "enum", "minimum", "maximum", "description"))
        numeric = spec["type"] in ("number", "integer")
        check(numeric or spec["type"] in ("string", "boolean"), here, "scalar parameter type", spec["type"])
        check(isinstance(spec["unit"], str) and spec["unit"], here + "/unit", "unit or 'none'", spec["unit"])
        for bound in ("minimum", "maximum"):
            if bound in spec:
                check(
                    numeric and type(spec[bound]) in (int, float),
                    here + "/" + bound,
                    "numeric bound",
                    spec[bound],
                )
        if "enum" in spec:
            check(
                isinstance(spec["enum"], list) and spec["enum"],
                here + "/enum",
                "nonempty array",
                spec["enum"],
            )
        if "default" in spec:
            error = argument_error(key, {"properties": {key: spec}}, {key: spec["default"]})
            check(not error, here + "/default", spec, spec["default"])
    required = schema.get("required", [])
    check(
        isinstance(required, list) and all(isinstance(k, str) and k in props for k in required),
        path + "/required",
        "declared parameter names",
        required,
    )


def _bind(obj, params):
    if isinstance(obj, dict):
        if set(obj) == {"$param"}:
            key = obj["$param"]
            check(isinstance(key, str) and key in params, "/recipe/$param", list(params), key)
            return params[key]
        return {k: _bind(v, params) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_bind(v, params) for v in obj]
    return obj


class Registry:
    def __init__(self, declarations, adapters=None):
        self.adapters = adapters or {}
        self.specs = {}
        check(isinstance(declarations, list), "/components", "list of manifests", type(declarations).__name__)
        for index, spec in enumerate(declarations):
            path = f"/components/{index}"
            fields(
                spec,
                path,
                ("id", "version", "schema", "sockets", "outputs", "dependencies", "preview", "export"),
                ("recipe", "description"),
            )
            key = reference(f"{spec['id']}@{spec['version']}", path)
            check(key not in self.specs, path, "unique component", key)
            _schema(spec["schema"], path + "/schema")
            for field in ("sockets", "outputs", "dependencies", "preview", "export"):
                items = spec[field]
                check(
                    isinstance(items, list) and all(isinstance(x, str) and x for x in items),
                    path + "/" + field,
                    "list of names",
                    items,
                )
            if "recipe" in spec:
                check(isinstance(spec["recipe"], dict), path + "/recipe", "data object", spec["recipe"])
            self.specs[key] = spec

    def catalog(self):
        return {
            key: dict(
                spec,
                implementation="recipe"
                if "recipe" in spec
                else "registered"
                if key in self.adapters
                else "missing",
            )
            for key, spec in self.specs.items()
        }

    def _require(self, key, path, mode, target, seen, chain=()):
        reference(key, path)
        if key in seen:
            return
        check(key not in chain and len(chain) < 64, path, "acyclic component dependencies", [*chain, key])
        versions = [k for k in self.specs if k.split("@")[0] == key.split("@")[0]]
        check(
            key in self.specs,
            path,
            key,
            versions,
            "Declare the exact component version in /components.",
            "version_mismatch" if versions else "missing_component",
        )
        spec = self.specs[key]
        check(
            "recipe" in spec or isinstance(self.adapters.get(key), Adapter),
            path,
            key,
            None,
            "Register the trusted adapter in the host process or supply a data recipe.",
            "missing_implementation",
        )
        if mode:
            check(
                target in spec[mode],
                path,
                spec[mode],
                target,
                f"Choose a supported {mode} target for {key}.",
                "unsupported_target",
            )
        for child in spec["dependencies"]:
            self._require(child, f"{key}/dependencies", mode, target, seen, (*chain, key))
        seen.add(key)

    def _inputs(self, tracks, index, adapter):
        track = tracks[index]
        for field, required in (adapter.inputs or {}).items():
            data = track.get("data", {})
            if field not in data:
                continue
            ref = data[field]
            path = f"{track['path']}/data/{field}"
            upstream = next((t for t in tracks[:index] if t["id"] == ref), None)
            check(
                upstream is not None and "component" in upstream,
                path,
                "earlier component track",
                ref,
                "Connect an earlier track by ID.",
                "missing_upstream",
            )
            outputs = self.specs[upstream["component"]]["outputs"]
            check(
                set(required) <= set(outputs),
                path,
                list(required),
                outputs,
                "Choose a track providing these outputs.",
                "missing_output",
            )
            start = track["startTick"]
            end = track["endTick"]
            left, right = upstream["startTick"], upstream["endTick"]
            if right is None:
                covered = start == left and end is None
            else:
                covered = left <= start < right and (end is None or end <= right)
            check(
                covered,
                path,
                [start, end],
                [left, right],
                "Extend the upstream interval to cover this track.",
                "inactive_upstream",
            )

    def _kwargs(self, adapter):
        return {"cast": deepcopy(self.cast)} if adapter.contextual else {}

    def prepare(self, tracks, sockets, mode=None, target=None, *, cast=None):
        self.cast = cast
        seen = set()
        for index, track in enumerate(tracks):
            if "component" not in track:
                continue
            path = track["path"]
            key = track["component"]
            self._require(key, path + "/component", mode, target, seen)
            spec = self.specs[key]
            for socket in spec["sockets"]:
                check(
                    socket in sockets,
                    path + "/component",
                    socket,
                    sorted(sockets),
                    f"Add {socket} to anchors or the EntityStudio trace.",
                    "missing_socket",
                )
            schema = spec["schema"]
            values = {k: v["default"] for k, v in schema["properties"].items() if "default" in v}
            params = track.get("params", {})
            check(isinstance(params, dict), path + "/params", "object", params)
            values.update(params)
            error = argument_error(key, dict(schema, additionalProperties=False), values)
            if error:
                raise Problem("invalid_parameters", path + "/params", schema, params, error["message"])
            track["params"] = values
            if "recipe" in spec:
                track["recipe"] = _bind(spec["recipe"], values)
            else:
                adapter = self.adapters[key]
                self._inputs(tracks, index, adapter)
                if adapter.validate:
                    adapter.validate(deepcopy(track), **self._kwargs(adapter))

    def export(self, track, target):
        if "component" not in track or "recipe" in track:
            return track
        adapter = self.adapters[track["component"]]
        return dict(track, compiled=adapter.export(deepcopy(track), target, **self._kwargs(adapter)))

    def sampler(self, track, context):
        """One independent state per track per request. Caller processes sorted unique ticks."""
        if "component" not in track or "recipe" in track:
            return None
        adapter = self.adapters[track["component"]]
        cursor = track["startTick"]
        state = None

        def at(t, upstream):
            nonlocal cursor, state
            if adapter.advance:
                while cursor <= t:
                    state = adapter.advance(context(track, cursor), state)
                    cursor += 1
            inputs = context(track, t)
            inputs["upstream"] = deepcopy(upstream)
            sample = adapter.sample(inputs, deepcopy(state))
            encode(sample)  # Only JSON data crosses the adapter boundary.
            return sample

        return at
