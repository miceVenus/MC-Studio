"""Data-oriented effects authoring tools."""

import base64
from pathlib import Path

from studio_common.project import Project as BaseProject
from studio_common.project import fresh, sha


class Project(BaseProject):
    studio = "vfx"

    def frame(self, tick, **params):
        return self.request("frame", tick=tick, **params)

    def markers(self, after=-1, through=None):
        return self.request("markers", after=after, through=through)

    def bake(self, output, substeps=1):
        data = self.request("bake", substeps=substeps)
        raw = base64.b64decode(data.pop("data"), validate=True)
        fresh(output, raw)
        return {"path": str(Path(output).absolute()), "sha256": sha(raw), "revision": self.revision, **data}
