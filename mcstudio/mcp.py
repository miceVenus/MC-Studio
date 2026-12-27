"""Merge the native MCP catalogs without rewriting tool names or content blocks."""

from importlib import import_module

from studio_common import mcp
from studio_common import mcp_transport as transport

from .workspace import MODULES


class Server:
    def __init__(self, root, name, modules):
        self.root = root
        self.routes = {}
        self.tools = []
        selected = set(modules)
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
        self.projects = {}
        for module in ("vfx", "world"):
            if module in selected:
                self.projects[module] = import_module(MODULES[module][0]).Project
                for tool in mcp.tools(module):
                    self.register(tool, module)
        self.instructions = "Enabled modules: " + ", ".join(sorted(set(self.routes.values())))

    def register(self, tool, module):
        name = tool["name"]
        if name in self.routes:
            raise ValueError(f"Duplicate tool {name}")
        self.routes[name] = module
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
        if module == "block":
            return self.scenes.dispatch(self.workspace, req)
        if module in ("bridge", "battle", "entity"):
            return self.bridge.receive(req)
        result = mcp.call(self.projects[module], self.root, name, args)
        return transport.success(req["id"], result)


def serve(root, name, modules):
    server = Server(root, name, modules)
    transport.serve_stdio(server.receive)
