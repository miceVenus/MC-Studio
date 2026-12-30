"""Use MC Studio's shared code, with a private copy for standalone distributions."""

try:
    from studio_common import arena, atomic, browser, combat_clock, java_names, jdk, neoforge, rig
except ImportError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import arena, atomic, browser, combat_clock, java_names, jdk, neoforge, rig

__all__ = ["arena", "neoforge", "atomic", "browser", "combat_clock", "java_names", "jdk", "rig"]
