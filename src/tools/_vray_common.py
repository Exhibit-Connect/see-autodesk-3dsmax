"""Shared helpers for the V-Ray tool modules (vray_ops, vray_lights, vray_render).

Not a tool module: nothing in this file registers with MCP. It holds the
version-agnostic building blocks the V-Ray tools share:

- runtime feature detection of V-Ray (renderer-class probing, never version
  gating),
- case-insensitive property-name resolution with fuzzy suggestions on a miss,
- MAXScript generators for guarded (isProperty-checked) property get/set,
- structured error payloads for "V-Ray missing/inactive" situations.

All scene access still goes through ``client.send_command`` in the tool
modules; helpers here only build scripts and interpret results.
"""

from __future__ import annotations

import json
import re
from difflib import get_close_matches
from typing import Any, Iterable

from src.helpers.maxscript import safe_string

# Same in-band error marker the MAXScript listener uses (see src/tools/execute.py).
MAXSCRIPT_ERROR_SENTINEL = "__MCP_MS_ERR__:"


# ---------------------------------------------------------------------------
# Renderer-class classification (feature detection, never version gating)
# ---------------------------------------------------------------------------

def normalize_class_token(value: str) -> str:
    """Lowercase and strip separators so 'V_Ray_6_hotfix_3' == 'vray6hotfix3'."""
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def is_vray_class(class_string: str) -> bool:
    """True when a renderer/element class string names a V-Ray class."""
    return normalize_class_token(class_string).startswith("vray")


def is_vray_gpu_class(class_string: str) -> bool:
    return is_vray_class(class_string) and "gpu" in normalize_class_token(class_string)


def match_renderer_class(requested: str, classes: list[str]) -> tuple[str | None, list[str]]:
    """Match a user token like 'vray', 'vray gpu', 'corona' to an installed
    renderer class string. Returns (match_or_None, candidates)."""
    token = normalize_class_token(requested)
    if not token:
        return None, []

    normalized = [(cls, normalize_class_token(cls)) for cls in classes]
    for cls, norm in normalized:
        if norm == token:
            return cls, [cls]

    candidates = [cls for cls, norm in normalized if token in norm]
    if candidates:
        if len(candidates) == 1:
            return candidates[0], candidates
        if "gpu" in token:
            gpu = [cls for cls in candidates if is_vray_gpu_class(cls)]
            if len(gpu) == 1:
                return gpu[0], candidates
        else:
            # Plain "vray" (or another ambiguous token): prefer the non-GPU class.
            non_gpu = [cls for cls in candidates if "gpu" not in normalize_class_token(cls)]
            if len(non_gpu) == 1:
                return non_gpu[0], candidates
        return None, candidates

    lowered = {cls.lower(): cls for cls in classes}
    close = get_close_matches(requested.lower(), list(lowered), n=5, cutoff=0.5)
    return None, [lowered[c] for c in close]


# ---------------------------------------------------------------------------
# Property-name resolution + fuzzy suggestions
# ---------------------------------------------------------------------------

def property_suggestions(requested: str, available: Iterable[str], limit: int = 8) -> list[str]:
    """Nearest available property names for a missed lookup: substring matches
    first, then difflib close matches."""
    available = list(available)
    req = (requested or "").strip().lower()
    ordered: list[str] = []
    if req:
        for prop in available:
            if req in prop.lower() and prop not in ordered:
                ordered.append(prop)
    lowered = {}
    for prop in available:
        lowered.setdefault(prop.lower(), prop)
    for match in get_close_matches(req, list(lowered), n=limit, cutoff=0.55):
        canonical = lowered[match]
        if canonical not in ordered:
            ordered.append(canonical)
    return ordered[:limit]


def resolve_property_names(
    requested: Iterable[str],
    available: Iterable[str],
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Case-insensitively resolve requested names to canonical property names.

    Returns (resolved, misses): resolved maps request -> canonical name;
    misses maps request -> nearest-candidate suggestions.
    """
    available = list(available)
    lookup: dict[str, str] = {}
    for prop in available:
        lookup.setdefault(prop.lower(), prop)

    resolved: dict[str, str] = {}
    misses: dict[str, list[str]] = {}
    for req in requested:
        canonical = lookup.get((req or "").strip().lower())
        if canonical is not None:
            resolved[req] = canonical
        else:
            misses[req] = property_suggestions(req, available)
    return resolved, misses


# ---------------------------------------------------------------------------
# Structured errors
# ---------------------------------------------------------------------------

def vray_required_error(current_renderer: str, vray_classes: list[str], *, action: str) -> dict[str, Any]:
    """Structured error for tools that need V-Ray as the active production renderer."""
    installed = bool(vray_classes)
    if installed:
        message = (
            f"V-Ray is not the active renderer — current renderer is {current_renderer}. "
            f"Cannot {action} until V-Ray is the production renderer."
        )
        fix = (
            'Call set_renderer(renderer="vray") to make V-Ray the production renderer, '
            "then retry. Use vray_status() to check the result."
        )
    else:
        message = (
            f"V-Ray does not appear to be installed in this 3ds Max (no V-Ray renderer "
            f"classes found; current renderer is {current_renderer}). Cannot {action}."
        )
        fix = (
            "Install V-Ray for this 3ds Max version (ask the admin), restart 3ds Max, "
            "then check again with vray_status()."
        )
    return {
        "status": "error",
        "error_type": "VRayNotActive" if installed else "VRayNotInstalled",
        "error": message,
        "current_renderer": current_renderer,
        "vray_installed": installed,
        "vray_renderer_classes": vray_classes,
        "hint": {"how_to_fix": fix},
    }


def unknown_properties_error(
    misses: dict[str, list[str]],
    *,
    target_label: str,
) -> dict[str, Any]:
    """Structured error listing missed property names with nearest candidates."""
    parts = []
    for req, suggestions in misses.items():
        if suggestions:
            parts.append(f"{req!r} (did you mean: {', '.join(suggestions)})")
        else:
            parts.append(f"{req!r} (no similar property found)")
    return {
        "status": "error",
        "error_type": "UnknownProperty",
        "error": f"Unknown propert{'ies' if len(misses) != 1 else 'y'} on {target_label}: " + "; ".join(parts),
        "unknown_properties": misses,
        "hint": {
            "message": (
                "Property names differ between V-Ray versions. Pick one of the suggested "
                "names, or list the real names first (vray_get_settings with a "
                "property_filter, or vray_node_properties with action='list')."
            ),
        },
    }


# ---------------------------------------------------------------------------
# MAXScript value formatting
# ---------------------------------------------------------------------------

def ms_string_array(values: Iterable[str]) -> str:
    return "#(" + ", ".join(f'"{safe_string(v)}"' for v in values) + ")"


def ms_path(path: str) -> str:
    """Escape a file path for a MAXScript string literal (forward slashes)."""
    return safe_string((path or "").replace("\\", "/"))


def ms_float(value: float) -> str:
    return repr(float(value))


def ms_bool(value: bool) -> str:
    return "true" if value else "false"


def ms_point3(values: Iterable[float]) -> str:
    vals = [float(v) for v in values]
    if len(vals) != 3:
        raise ValueError("position must have exactly 3 numbers: [x, y, z]")
    return f"[{vals[0]!r}, {vals[1]!r}, {vals[2]!r}]"


def ms_color(rgb: Iterable[int]) -> str:
    vals = [max(0, min(255, int(v))) for v in rgb]
    if len(vals) != 3:
        raise ValueError("color must have exactly 3 numbers: [red, green, blue] 0-255")
    return f"(color {vals[0]} {vals[1]} {vals[2]})"


# ---------------------------------------------------------------------------
# MAXScript builders
# ---------------------------------------------------------------------------

# One probe for everything the V-Ray tools need to know about the render setup:
# active renderer class, installed renderer classes, a guarded version probe,
# and the property names of the current renderer (getPropNames).
VRAY_PROBE_SCRIPT = """(
    local esc = MCP_Server.escapeJsonString
    local cur = ((classOf renderers.current) as string)
    local rArr = ""
    local rClasses = RendererClass.classes
    for i = 1 to rClasses.count do (
        if i > 1 do rArr += ","
        rArr += "\\"" + (esc (rClasses[i] as string)) + "\\""
    )
    local vver = ""
    try (if vrayVersion != undefined do vver = ((vrayVersion()) as string)) catch ()
    local pArr = ""
    local props = #()
    try (props = getPropNames renderers.current) catch ()
    for i = 1 to props.count do (
        if i > 1 do pArr += ","
        pArr += "\\"" + (esc (props[i] as string)) + "\\""
    )
    "{\\"renderer\\":\\"" + (esc cur) + "\\",\\"renderer_classes\\":[" + rArr + "],\\"version_probe\\":\\"" + (esc vver) + "\\",\\"props\\":[" + pArr + "]}"
)"""


# Reusable guarded-setter helpers. isProperty checks before every write and a
# per-write try/catch keep this safe across V-Ray versions with different
# property surfaces; nested fns reference MCP_Server directly because
# MAXScript local fns cannot see enclosing locals.
MS_HELPER_FNS = """fn mcpJArr arr = (
        local s = "["
        for i = 1 to arr.count do (
            if i > 1 do s += ","
            s += "\\"" + (MCP_Server.escapeJsonString (arr[i] as string)) + "\\""
        )
        s + "]"
    )
    fn trySetProp obj propNames val = (
        local setName = ""
        for pn in propNames while setName == "" do (
            if (isProperty obj (pn as name)) then (
                try (setProperty obj (pn as name) val; setName = (pn as string)) catch ()
            )
        )
        setName
    )
    fn trySetAllProps obj propNames val = (
        local setNames = #()
        for pn in propNames do (
            if (isProperty obj (pn as name)) then (
                try (setProperty obj (pn as name) val; append setNames (pn as string)) catch ()
            )
        )
        setNames
    )
    fn recProp lbl setName appliedArr skippedArr = (
        if setName == "" then (append skippedArr lbl) else (append appliedArr (lbl + " -> " + setName))
        ok
    )
    fn recProps lbl setNames appliedArr skippedArr = (
        if setNames.count == 0 then (append skippedArr lbl) else (
            for sn in setNames do append appliedArr (lbl + " -> " + sn)
        )
        ok
    )"""


def build_get_properties_script(
    target_block: str,
    prop_names: list[str],
    *,
    missing_message: str = "Error: target not found",
) -> str:
    """Script that reads the given properties off ``tgt`` (defined by
    target_block) and returns them as a JSON object, one try/catch per read."""
    return (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f"    {target_block}\n"
        "    if tgt == undefined then (\n"
        f'        "{safe_string(missing_message)}"\n'
        "    ) else (\n"
        f"        local wanted = {ms_string_array(prop_names)}\n"
        '        local out = ""\n'
        "        for i = 1 to wanted.count do (\n"
        '            local v = "<unreadable>"\n'
        "            try (v = ((getProperty tgt (wanted[i] as name)) as string)) catch ()\n"
        '            if i > 1 do out += ","\n'
        '            out += "{\\"name\\":\\"" + (esc wanted[i]) + "\\",\\"value\\":\\"" + (esc v) + "\\"}"\n'
        "        )\n"
        '        "{\\"class\\":\\"" + (esc ((classOf tgt) as string)) + "\\",\\"props\\":[" + out + "]}"\n'
        "    )\n"
        ")"
    )


def build_set_properties_script(
    target_block: str,
    pairs: list[tuple[str, str]],
    *,
    missing_message: str = "Error: target not found",
) -> str:
    """Script that sets (name, maxscript_value_literal) pairs on ``tgt``.

    Every set is guarded with isProperty and its own try/catch; the response
    is a JSON array with before/after values so callers can report the change.
    """
    blocks = []
    for prop, value in pairs:
        prop_literal = safe_string(prop)
        blocks.append(
            "        (\n"
            f'            local pn = ("{prop_literal}" as name)\n'
            '            local b = "<unreadable>"\n'
            "            try (b = ((getProperty tgt pn) as string)) catch ()\n"
            '            local a = "<unreadable>"\n'
            '            local err = ""\n'
            "            if (isProperty tgt pn) then (\n"
            f"                try (setProperty tgt pn ({value}); a = ((getProperty tgt pn) as string)) catch (err = (getCurrentException()))\n"
            "            ) else (\n"
            '                err = "not a property on this object"\n'
            "            )\n"
            '            if out.count > 0 do out += ","\n'
            '            out += "{\\"name\\":\\"" + (esc (pn as string)) + "\\",\\"before\\":\\"" + (esc b) + "\\",\\"after\\":\\"" + (esc a) + "\\",\\"error\\":\\"" + (esc err) + "\\"}"\n'
            "        )\n"
        )
    return (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f"    {target_block}\n"
        "    if tgt == undefined then (\n"
        f'        "{safe_string(missing_message)}"\n'
        "    ) else (\n"
        '        local out = ""\n'
        + "".join(blocks)
        + '        "{\\"class\\":\\"" + (esc ((classOf tgt) as string)) + "\\",\\"changes\\":[" + out + "]}"\n'
        "    )\n"
        ")"
    )


def node_target_block(node_name: str) -> str:
    return f'local tgt = getNodeByName "{safe_string(node_name)}"'


# ---------------------------------------------------------------------------
# Response interpretation
# ---------------------------------------------------------------------------

def json_or_passthrough(raw: Any) -> Any:
    """Parse a JSON tool result from Max; convert MAXScript sentinel errors to
    structured errors; pass plain strings through for the envelope to classify."""
    if not isinstance(raw, str):
        return raw
    stripped = raw.strip()
    if stripped.startswith(MAXSCRIPT_ERROR_SENTINEL):
        return {
            "status": "error",
            "error_type": "MAXScriptError",
            "error": stripped[len(MAXSCRIPT_ERROR_SENTINEL):].strip(),
        }
    if stripped[:1] in "[{":
        try:
            return json.loads(stripped)
        except (ValueError, TypeError):
            pass
    return raw


def run_vray_probe(client: Any) -> dict[str, Any] | str:
    """Run VRAY_PROBE_SCRIPT and return the parsed probe dict, or an error
    string/dict to hand straight back to the caller."""
    response = client.send_command(VRAY_PROBE_SCRIPT)
    data = json_or_passthrough(response.get("result", ""))
    if isinstance(data, dict) and "renderer" in data:
        return data
    if isinstance(data, (dict, str)):
        return data
    raise RuntimeError(f"Unexpected renderer probe response: {data!r}")


def probe_summary(probe: dict[str, Any]) -> dict[str, Any]:
    """Classify a probe result: installed / active / variant / classes."""
    current = str(probe.get("renderer", ""))
    classes = [str(c) for c in probe.get("renderer_classes", [])]
    vray_classes = [c for c in classes if is_vray_class(c)]
    active = is_vray_class(current)
    return {
        "current_renderer": current,
        "renderer_classes": classes,
        "vray_renderer_classes": vray_classes,
        "installed": bool(vray_classes),
        "active": active,
        "variant": ("GPU" if is_vray_gpu_class(current) else "CPU") if active else None,
        "version_probe": str(probe.get("version_probe", "")) or None,
        "props": [str(p) for p in probe.get("props", [])],
    }
