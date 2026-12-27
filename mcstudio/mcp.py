"""Merge the native MCP catalogs without rewriting tool names or content blocks."""

import sys
from importlib import import_module

from studio_common import mcp
from studio_common.project import MB, encode, loads

from . import __version__
from .workspace import MODULES


def failure(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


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

    def register(self, tool, module):
        name = tool["name"]
        if name in self.routes:
            raise ValueError(f"Duplicate tool {name}")
        self.routes[name] = module
        self.tools.append(tool)

    def receive(self, req):
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            return failure(None, -32600, "Invalid request")
        if "id" not in req:
            return None
        ident = req["id"]
        params = req.get("params", {})
        if not isinstance(params, dict):
            return failure(ident, -32602, "Expected an object")
        op = req["method"]
        if op == "initialize":
            version = params.get("protocolVersion")
            result = {
                "protocolVersion": version if version in mcp.PROTOCOLS else mcp.PROTOCOLS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mcstudio", "version": __version__},
                "instructions": "Enabled modules: " + ", ".join(sorted(set(self.routes.values()))),
            }
        elif op == "ping":
            result = {}
        elif op == "tools/list":
            result = {"tools": self.tools}
        elif op == "tools/call":
            name = params.get("name")
            args = params.get("arguments", {})
            if not isinstance(name, str) or name not in self.routes:
                return failure(ident, -32602, "Unknown or disabled tool")
            if not isinstance(args, dict):
                return failure(ident, -32602, "Expected an arguments object")
            module = self.routes[name]
            try:
                if module == "block":
                    return self.scenes.dispatch(self.workspace, req)
                if module in ("bridge", "battle", "entity"):
                    return self.bridge.receive(req)
                result = mcp.call(self.projects[module], self.root, name, args)
            except Exception as exc:
                # Invalid projects and failing subprocesses must not terminate other tools.
                result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        else:
            return failure(ident, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(root, name, modules):
    server = Server(root, name, modules)
    for raw in sys.stdin.buffer:
        try:
            if len(raw) > 8 * MB:
                raise ValueError("Request exceeds 8 MiB")
            request = loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            reply = failure(None, -32700, str(exc))
        else:
            reply = server.receive(request)
        if reply is not None:
            try:
                data = encode(reply).encode("utf-8")
            except (ValueError, TypeError, RecursionError):
                data = encode(failure(None, -32603, "Invalid tool result")).encode("utf-8")
            sys.stdout.buffer.write(data + b"\n")
            sys.stdout.buffer.flush()
