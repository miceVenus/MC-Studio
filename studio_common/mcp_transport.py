"""JSON-RPC framing and MCP discovery for the unified and project servers."""

import sys

from . import __version__
from .project import MB, encode, loads

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_REQUEST_BYTES = 8 * MB


def failure(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def success(ident, result):
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def respond(req, *, server, tools, call_tool, instructions=None):
    """Forward tools/call intact so native adapters can return their own JSON-RPC replies."""
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return failure(None, -32600, "Invalid request")
    if "id" not in req:
        return None
    ident = req["id"]
    params = req.get("params", {})
    if not isinstance(params, dict):
        return failure(ident, -32602, "Expected an object")
    method = req["method"]
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": server, "version": __version__},
        }
        if instructions:
            result["instructions"] = instructions
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tools}
    elif method == "tools/call":
        try:
            return call_tool(req)
        except Exception as exc:
            # A failing project or subprocess must not end the session.
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    else:
        return failure(ident, -32601, "Method not found")
    return success(ident, result)


def serve_stdio(receive):
    source, output = sys.stdin.buffer, sys.stdout.buffer
    while raw := source.readline(MAX_REQUEST_BYTES + 1):
        if len(raw) > MAX_REQUEST_BYTES:
            # Discard the rest of this line without buffering an unbounded request.
            while raw and not raw.endswith(b"\n"):
                raw = source.readline(MAX_REQUEST_BYTES + 1)
            reply = failure(None, -32700, "Request exceeds 8 MiB")
        else:
            try:
                req = loads(raw.decode("utf-8"))
            except (ValueError, RecursionError) as exc:
                reply = failure(None, -32700, str(exc))
            else:
                reply = receive(req)
        if reply is None:
            continue
        try:
            data = encode(reply).encode("utf-8")
        except (ValueError, TypeError, RecursionError):
            data = encode(failure(None, -32603, "Invalid tool result")).encode("utf-8")
        output.write(data + b"\n")
        output.flush()
