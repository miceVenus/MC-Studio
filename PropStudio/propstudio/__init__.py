"""PropStudio for Minecraft Java 1.21.1."""

from .project import MaterialFamily, Project
from .validation import FORMAT, VERSION, PropError

__version__ = VERSION
__all__ = ["FORMAT", "MaterialFamily", "Project", "PropError", "__version__"]
