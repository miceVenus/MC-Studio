"""Java package rules shared by the source exporters."""

import re

RESERVED = frozenset(
    """
    abstract assert boolean break byte case catch char class const continue default do double
    else enum extends final finally float for goto if implements import instanceof int interface
    long native new package private protected public return short static strictfp super switch
    synchronized this throw throws transient try void volatile while true false null _
    """.split()
)
_IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


def valid_package(name, *, identifier=_IDENTIFIER, reserved=RESERVED):
    """Check every segment using the exporter's identifier and reserved-word policies."""
    return isinstance(name, str) and all(
        identifier.fullmatch(part) and part not in reserved for part in name.split(".")
    )
