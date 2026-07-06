import logging
import os
import sys
from importlib import import_module
from functools import lru_cache
from pathlib import Path
from mcp.server.fastmcp import FastMCP
from .max_client import MaxClient
from .tool_response import make_structured_tool

logging.basicConfig(level=logging.INFO, format="%(message)s")

mcp = FastMCP("3dsmax-mcp")
client = MaxClient()

if __name__ == "__main__" and __spec__ is not None:
    sys.modules.setdefault(__spec__.name, sys.modules[__name__])


def _install_structured_tool_results() -> None:
    """Register MCP tools with stable JSON envelopes while keeping raw callables."""
    raw_tool = mcp.tool

    def structured_tool(*decorator_args, **decorator_kwargs):
        if decorator_args and callable(decorator_args[0]) and len(decorator_args) == 1 and not decorator_kwargs:
            fn = decorator_args[0]
            wrapped = make_structured_tool(
                fn,
                before_call=client.clear_last_response,
                transport_provider=client.get_last_transport,
            )
            raw_tool(wrapped)
            return fn

        raw_decorator = raw_tool(*decorator_args, **decorator_kwargs)

        def decorate(fn):
            wrapped = make_structured_tool(
                fn,
                before_call=client.clear_last_response,
                transport_provider=client.get_last_transport,
            )
            raw_decorator(wrapped)
            return fn

        return decorate

    mcp.tool = structured_tool  # type: ignore[method-assign]


_install_structured_tool_results()

CORE_TOOL_MODULES = (
    "execute",
    "bridge",
    "capabilities",
    "session_context",
    "query_scene",
    "scene_query",
    "scene_manage",
    "objects",
    "transform",
    "orientation",
    "hierarchy",
    "selection",
    "visibility",
    "clone",
    "modifiers",
    "materials",
    "material_ops",
    "material_network",
    "palette_laydown",
    "smart_import",
    "material_replace",
    "inspect",
    "plugins",
    "organize",
    "viewport",
    # "advancedvision",  # WIP — code kept & compiled, tool not exposed yet
    "identify",
    "file_access",
    "learning",
    "controllers",
    "keyframes",
    "tool_test",
)

SPECIALTY_TOOL_MODULES = (
    "chat",
    "data_channel",
    "effects",
    "floor_plan",
    "railclone",
    "render",
    "render_automations",
    "scattering",
    "state_sets",
    "tyflow",
    "vray_lights",
    "vray_ops",
    "vray_render",
    "wire_params",
)


def _tool_profile() -> str:
    value = os.environ.get("MCP_TOOL_PROFILE") or os.environ.get("THREEDSMAX_MCP_TOOL_PROFILE") or "full"
    value = value.strip().lower()
    return value if value in {"core", "full"} else "full"


def _register_tool_modules() -> None:
    modules = list(CORE_TOOL_MODULES)
    if _tool_profile() == "full":
        modules.extend(SPECIALTY_TOOL_MODULES)
    for name in modules:
        import_module(f".tools.{name}", package=__package__)


# Import tool modules to trigger @mcp.tool() registration. Default is full;
# set MCP_TOOL_PROFILE=core to limit registration to everyday tool modules.
_register_tool_modules()


SKILL_RESOURCE_URI = "resource://3dsmax-mcp/skill"
SKILL_FILE = (
    Path(__file__).resolve().parent.parent / "skills" / "3dsmax-mcp-dev" / "SKILL.md"
)


@lru_cache(maxsize=1)
def _read_skill_file() -> str:
    """Read the local skill guide once and cache it for prompt/resource calls."""
    try:
        return SKILL_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        logging.warning("Skill file not found: %s", SKILL_FILE)
        return "Skill file not found."
    except OSError as exc:
        logging.warning("Could not read skill file %s: %s", SKILL_FILE, exc)
        return "Skill file could not be loaded."


@mcp.resource(SKILL_RESOURCE_URI)
def get_skill() -> str:
    """3ds Max MCP development guide exposed as an MCP resource."""
    return _read_skill_file()


@mcp.prompt()
def max_assistant() -> str:
    """Default assistant instructions for MCP clients like Claude Desktop."""
    base_rules = (
        "You are a 3ds Max assistant connected via MCP.\n"
        "For user requests about the live 3ds Max scene, call the MCP tool that matches the task directly.\n"
        "Do not inspect repository source files, run Python imports, or run repository tests for live scene requests unless the user explicitly asks for repo/debug/test work or direct MCP tools are unavailable.\n"
        "Do not call get_bridge_status or get_session_context as a session preamble or before every task.\n"
        "Use get_bridge_status only when a tool fails with a connection/transport error and you need to diagnose the bridge.\n"
        "Use query_scene(action=overview|filter|class|property|selection|delta) for scene reads.\n"
        "Use get_session_context only when the user explicitly wants bridge + capabilities + scene + selection in one call.\n"
        "Use inspect_track_view to browse an object's animation/controller hierarchy before targeting a specific param_path.\n"
        "When working with plugins or unfamiliar classes, use discover_plugin_surface or get_plugin_manifest.\n"
        "Use inspect_plugin_class before making assumptions about a plugin class surface.\n"
        "Use inspect_plugin_instance for live plugin objects when generic object inspection is too shallow.\n"
        "Plugin resources are available under resource://3dsmax-mcp/plugins/{plugin_name}/manifest, /guide, /recipes, and /gotchas.\n"
        "For tyFlow maintenance, inspect with get_tyflow_info first; enable include_flow_properties/include_event_properties/include_operator_properties for deep readback before edits.\n"
        "For tyFlow creation/mutation, use create_tyflow, modify_tyflow_operator, set_tyflow_shape, set_tyflow_physx, and get_tyflow_particles.\n"
        "For RailClone maintenance, use get_railclone_style_graph to read the exposed style graph (bases/segments/parameters) before edits.\n"
        "Prefer dedicated tools over raw MAXScript when available.\n"
        "Inspect objects/properties before edits when you do not already have the needed data.\n"
        "After any meaningful mutation, verify with query_scene(action=delta) or re-inspect.\n"
        "Work in natural language with the user, but keep tool usage structured and explicit.\n"
        "DO NOT render unless the user asks.\n"
        "Use capture_viewport for fast viewport context.\n"
        "MCP tool replies default to minimal tripback: `{ok, result}` on success, `{ok, error}` on failure (transport only when present on errors). Set MCP_TRIPBACK_MODE=full for elapsed_ms and full transport metadata.\n"
        "If ok is false, read error.message before retrying or choosing a fallback.\n"
        f"Reference resource: {SKILL_RESOURCE_URI}\n"
        "Load the reference resource only when you need detailed project rules or MAXScript examples.\n"
    )
    return base_rules


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
