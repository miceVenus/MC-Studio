"""Use MC Studio's shared code, with a private copy for standalone distributions."""

try:
    from studio_common import atomic, jdk, tool_help
except ImportError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import atomic, jdk, tool_help

__all__ = ["atomic", "jdk", "tool_help"]
