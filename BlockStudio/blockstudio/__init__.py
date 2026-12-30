"""Local, agent-first tools for authoring Minecraft Java structures."""

from .analysis import analyze
from .arena import Arena, arena_schema, sample_arena
from .arena_check import compare_arena
from .arena_io import export_arena, verify_arena
from .arena_timing import check_arena_timing
from .cache import CompileCache
from .catalog import Catalog
from .chunks import assemble, split
from .common import StudioError
from .compiler import compile_scene
from .integrity import audit_integrity, audit_supports, render_issues
from .interface import request
from .journey import MovementRule, audit_journey
from .journey_bridge import bridge_plan, follow_route, verify_run
from .level import Level, LevelView
from .markers import export_markers
from .nbt import typed
from .picking import PickMap, pick
from .playtest_bridge import playtest, playtest_suite
from .playtest_review import check_playtest, compare_playtests
from .project import Document, Project, patch_scene
from .render import render
from .resources import audit_resources, scan
from .review import compare_views
from .route_cli import open_map
from .routes import audit_routes, route_summary
from .scene import Group, Scene
from .states import audit_states
from .structure import inspect_structure
from .templates import export_template, import_template
from .volume import PackedMap
from .voxelize import voxelize
from .wayfinding import audit_guidance
from .web import project_web, web_export, web_sample, web_verify
from .web_geometry import polyline, sample_path, web_geometry
from .web_grid import TerrainGrid, assess_site
from .web_markers import validate_web
from .web_placement import read_placement

__all__ = [
    "Arena",
    "arena_schema",
    "sample_arena",
    "compare_arena",
    "check_arena_timing",
    "export_arena",
    "verify_arena",
    "playtest",
    "playtest_suite",
    "check_playtest",
    "compare_playtests",
    "MovementRule",
    "audit_journey",
    "audit_guidance",
    "bridge_plan",
    "follow_route",
    "verify_run",
    "audit_integrity",
    "audit_supports",
    "render_issues",
    "audit_states",
    "inspect_structure",
    "Level",
    "LevelView",
    "open_map",
    "audit_routes",
    "route_summary",
    "PackedMap",
    "export_markers",
    "web_export",
    "web_verify",
    "validate_web",
    "project_web",
    "read_placement",
    "web_geometry",
    "web_sample",
    "sample_path",
    "polyline",
    "TerrainGrid",
    "assess_site",
    "audit_resources",
    "scan",
    "request",
    "compare_views",
    "voxelize",
    "Catalog",
    "Group",
    "Scene",
    "StudioError",
    "compile_scene",
    "export_template",
    "import_template",
    "typed",
    "PickMap",
    "pick",
    "render",
    "Project",
    "Document",
    "patch_scene",
    "CompileCache",
    "split",
    "assemble",
    "analyze",
]
__version__ = "0.7.0"
