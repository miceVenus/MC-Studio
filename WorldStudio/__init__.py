"""Terrain authoring tools with a read-only column adapter."""

from studio_common.project import Project as BaseProject


class Project(BaseProject):
    studio = "world"

    def survey(self, *, count=50, seeds=None):
        return self.request("survey", count=count, seeds=seeds)

    def grid(self):
        return self.request("grid")

    def review(self):
        return type(self)(self.request("review"))
