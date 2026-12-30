"""Backward-compatible checkout launcher for the optional joint adapter sample."""

from mcstudio.linked import ROOT, SUITE, adapters, launch, project

__all__ = ["ROOT", "SUITE", "adapters", "project"]

if __name__ == "__main__":
    launch()
