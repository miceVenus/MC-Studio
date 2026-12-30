"""Test-only adapter. Standalone release and embedded exports never register GameBridge hooks."""

from .java import template
from .validation import VERSION, require


def include(pack, java, package, install, mode):
    require(mode == "standalone", "The lab must be a separate standalone build")
    require(any(b.rig for b in pack.blocks.values()), "The L2 lab requires a project with a motion component")
    require(pack.ns != "gamebridge", "Use a separate namespace for your test mod")
    install.append("        PropLab.install(bus);")
    java["Motion"] = java["Motion"].replace("// @prop_sync", "PropLab.sent(server, packet, watchers.size());")
    sit = ""
    if any("seat" in b.components for b in pack.blocks.values()):
        sit = """            case "sit" -> row("ok", subject instanceof LivingEntity rider && PropActions.sit(rider, pos));"""
    java["PropLab"] = template(
        "PropLab",
        package,
        pack.ns,
        lab=True,
        SIT=sit,
        REVISION=pack.revision,
        VERSION=VERSION,
        SIT_ACTION=',"sit"' if sit else "",
    )
    java["LabView"] = template("LabView", package, pack.ns, lab=True)
