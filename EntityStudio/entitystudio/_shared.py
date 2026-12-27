"""Use MC Studio's shared code, with a private copy for standalone distributions."""

try:
    from studio_common import atomic, java_names, jdk
except ImportError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import atomic, java_names, jdk

__all__ = ["atomic", "java_names", "jdk"]
