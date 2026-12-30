"""Merge the native MCP catalogs without rewriting tool names or content blocks."""

import json
from importlib import import_module

from studio_common import mcp
from studio_common import mcp_transport as transport
from studio_common.tool_help import argument_error, error_result

from . import combat, guide, offline
from .workspace import MODULES


class Server:
    def __init__(self, root, name, modules, *, include_guide=False, adapters=None):
        self.root = root
        self.routes = {}
        self.tools = []
        self.schemas = {}
        self.unavailable = {}
        selected = set(modules)
        if "combat" in selected:
            self.adapters = adapters
            for tool in combat.TOOLS:
                self.register(tool, "combat")
        if "music" in selected:
            try:
                api = import_module("MusicStudio.api")
            except ModuleNotFoundError as exc:
                if exc.name not in {"MusicStudio", "MusicStudio.api", "MusicStudio.engine"}:
                    raise
                self.unavailable["music"] = f"Missing {exc.name}. Install the complete MusicStudio package."
            else:
                self.music = api
                for tool in api.TOOLS:
                    self.register(tool, "music")
        if selected & {"bridge", "battle", "entity"}:
            from gamebridge.mcp import Server as BridgeServer

            self.bridge = BridgeServer(name)
            for key in ("entity", "battle"):
                self.bridge.available[key] &= key in selected
            for tool in self.bridge.tools:
                prefix = tool["name"].split("_", 1)[0]
                module = prefix if prefix in ("battle", "entity") else "bridge"
                if module in selected:
                    self.register(tool, module)
        if "block" in selected:
            from blockstudio import mcp as scenes

            self.scenes = scenes
            self.workspace = scenes.Workspace(root)
            for tool in scenes.TOOLS:
                self.register(tool, "block")
        if "prop" in selected:
            from propstudio import mcp as props

            self.props = props
            for tool in props.TOOLS:
                self.register(tool, "prop")
        self.projects = {}
        for module in ("vfx", "world"):
            if module in selected:
                self.projects[module] = import_module(MODULES[module][0]).Project
                for tool in mcp.tools(module):
                    self.register(tool, module)
        for key, op in offline.OPERATIONS.items():
            if op.module in selected:
                self.register(op.tool(key), op.module)
        self.instructions = "Enabled modules: " + ", ".join(sorted(set(self.routes.values())))
        if include_guide:
            self.register(guide.TOOL, "mcstudio")
            self.instructions += ". Use mcstudio_guide to discover workflows and argument examples."

    def register(self, tool, module):
        name = tool["name"]
        if name in self.routes:
            raise ValueError(f"Duplicate tool {name}")
        self.routes[name] = module
        self.schemas[name] = tool["inputSchema"]
        self.tools.append(tool)

    def receive(self, req):
        return transport.respond(
            req, server="mcstudio", tools=self.tools, call_tool=self.call_tool, instructions=self.instructions
        )

    def call_tool(self, req):
        params = req.get("params", {})
        name = params.get("name")
        args = params.get("arguments", {})
        if not isinstance(name, str) or name not in self.routes:
            return transport.failure(req["id"], -32602, "Unknown or disabled tool")
        if not isinstance(args, dict):
            return transport.failure(req["id"], -32602, "Expected an arguments object")
        module = self.routes[name]
        if module in ("bridge", "battle", "entity") and name not in offline.OPERATIONS:
            return self.bridge.receive(req)
        if error := argument_error(name, self.schemas[name], args):
            if module == "music":
                error["example"] = self.music.EXAMPLES[name]
            if name in offline.OPERATIONS:
                error["example"] = offline.OPERATIONS[name].example
            return transport.success(req["id"], error_result(error))
        if module in ("mcstudio", "combat", "music") or name in offline.OPERATIONS:
            if name in offline.OPERATIONS:
                result = offline.run(self.root, name, args)
            elif module == "combat":
                result = combat.run(self.root, name, args, adapters=self.adapters)
            elif module == "music":
                result = self.music.run(self.root, name, args)
            else:
                result = guide.lookup(self, **args)
            return transport.success(
                req["id"],
                {
                    "isError": not result["ok"],
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "structuredContent": result,
                },
            )
        if module == "block":
            return self.scenes.dispatch(self.workspace, req)
        if module == "prop":
            return transport.success(req["id"], self.props.call(self.root, name, args))
        result = mcp.call(self.projects[module], self.root, name, args)
        return transport.success(req["id"], result)


def serve(root, name, modules, *, include_guide=False, adapters=None):
    server = Server(root, name, modules, include_guide=include_guide, adapters=adapters)
    transport.serve_stdio(server.receive)
