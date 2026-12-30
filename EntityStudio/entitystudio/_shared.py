"""Use MC Studio's shared code, with a private copy for standalone distributions."""

try:
    from studio_common import atomic, browser, java_names, jdk, neoforge, rig
except ImportError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import atomic, browser, java_names, jdk, neoforge, rig

__all__ = ["neoforge", "atomic", "browser", "java_names", "jdk", "rig"]
