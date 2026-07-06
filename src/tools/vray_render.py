"""V-Ray camera, render-setup, render-element, and frame-buffer tools.

Covers the render side of the V-Ray workflow: VRayPhysicalCamera creation and
exposure, render output settings (resolution, output file, bucket vs
progressive, noise threshold, denoiser), documented draft/production quality
presets, render elements (list/add/remove, validated against the classes the
installed V-Ray actually provides), and rendering with the result returned as
an image through the same mechanism as the viewport-capture tools.

Everything is feature-detected at runtime. Property writes go through
isProperty-guarded candidate lists so version differences degrade into a
reported "skipped" entry instead of an error.
"""

import os
from typing import Any

from ..server import mcp, client
from ..coerce import FloatList
from src.helpers.maxscript import safe_string
from .viewport import COMMS_DIR, _image_file_result
from ._vray_common import (
    MS_HELPER_FNS,
    is_vray_class,
    json_or_passthrough,
    ms_float,
    ms_path,
    ms_point3,
    normalize_class_token,
    probe_summary,
    property_suggestions,
    run_vray_probe,
    vray_required_error,
)

# Bucket/progressive codes for the V-Ray image sampler (V-Ray "Next" and
# later, which includes 5/6/7). The property itself is feature-detected.
IMAGE_SAMPLER_CODES = {"bucket": 0, "progressive": 1}

# Documented quality-preset bundles. Each entry is applied through
# isProperty-guarded candidate names, so properties a given V-Ray version does
# not expose are skipped (and reported) instead of failing. "set_all" entries
# write every existing candidate (e.g. both the bucket and the progressive
# noise threshold), the others stop at the first existing candidate.
VRAY_QUALITY_PRESETS: dict[str, tuple[dict[str, Any], ...]] = {
    "draft": (
        {"label": "noise threshold", "candidates": ("twoLevel_threshold", "progressive_noiseThreshold"), "value": "0.05", "set_all": True},
        {"label": "bucket max subdivs", "candidates": ("twoLevel_maxSubdivs", "imageSampler_maxSubdivs"), "value": "8"},
        {"label": "progressive max subdivs", "candidates": ("progressive_maxSubdivs",), "value": "20"},
        {"label": "progressive time limit (min)", "candidates": ("progressive_maxTime",), "value": "2.0"},
        {"label": "min shading rate", "candidates": ("options_minShadeRate", "imageSampler_shadingRate"), "value": "2"},
        {"label": "light cache subdivs", "candidates": ("lightcache_subdivs",), "value": "500"},
    ),
    "production": (
        {"label": "noise threshold", "candidates": ("twoLevel_threshold", "progressive_noiseThreshold"), "value": "0.01", "set_all": True},
        {"label": "bucket max subdivs", "candidates": ("twoLevel_maxSubdivs", "imageSampler_maxSubdivs"), "value": "24"},
        {"label": "progressive max subdivs", "candidates": ("progressive_maxSubdivs",), "value": "100"},
        {"label": "progressive time limit (min)", "candidates": ("progressive_maxTime",), "value": "0.0"},
        {"label": "min shading rate", "candidates": ("options_minShadeRate", "imageSampler_shadingRate"), "value": "6"},
        {"label": "light cache subdivs", "candidates": ("lightcache_subdivs",), "value": "1500"},
    ),
}

RENDER_TIMEOUT_DEFAULT = 600


def _probe() -> tuple[dict[str, Any] | None, Any]:
    probe = run_vray_probe(client)
    if not isinstance(probe, dict) or "renderer" not in probe:
        return None, probe
    return probe_summary(probe), None


def _require_vray(action: str) -> tuple[dict[str, Any] | None, Any]:
    summary, error = _probe()
    if error is not None:
        return None, error
    if not summary["active"]:
        return None, vray_required_error(
            summary["current_renderer"], summary["vray_renderer_classes"], action=action
        )
    return summary, None


def _applied_skipped_json() -> str:
    return (
        '        "{\\"renderer\\":\\"" + (esc ((classOf renderers.current) as string)) '
        '+ "\\",\\"applied\\":" + (mcpJArr applied) + ",\\"skipped\\":" + (mcpJArr skipped) + "}"\n'
    )


# ---------------------------------------------------------------------------
# Camera
# ---------------------------------------------------------------------------

@mcp.tool()
def create_vray_camera(
    name: str = "",
    position: FloatList | None = None,
    target_position: FloatList | None = None,
    from_viewport: bool = False,
    iso: float = 0.0,
    f_number: float = 0.0,
    shutter_speed: float = 0.0,
    focal_length: float = 0.0,
) -> Any:
    """Create a VRayPhysicalCamera, optionally matching the current viewport.

    from_viewport=True places the camera exactly where the active viewport is
    looking (the usual "make a camera from this view" workflow). Otherwise
    pass position [x, y, z] and target_position [x, y, z]. Exposure options
    use real photographic values: iso (film speed), f_number (aperture, e.g.
    8.0), shutter_speed (1/value seconds, e.g. 60 means 1/60s), focal_length
    in mm. Leave a value 0 to keep the camera default.

    Fails clearly when VRayPhysicalCamera is not installed; in that case a
    standard 3ds Max Physical Camera (create_object) is the fallback.
    """
    lines = ["            local cam = VRayPhysicalCamera()"]
    if name:
        lines.append(f'            cam.name = "{safe_string(name)}"')
    if from_viewport:
        lines.append("            cam.transform = (inverse (viewport.getTM()))")
        lines.append('            append applied "placed from current viewport"')
    else:
        if position is not None:
            lines.append(f"            cam.pos = {ms_point3(position)}")
        if target_position is not None:
            point = ms_point3(target_position)
            lines.extend(
                [
                    "            local tset = false",
                    f"            try (if cam.target != undefined do (cam.target.pos = {point}; tset = true)) catch ()",
                    "            if not tset do (",
                    f"                try (cam.target = Targetobject pos:{point}; tset = true) catch ()",
                    "            )",
                    '            if tset then (append applied "target position") else (append skipped "target position")',
                ]
            )
    if iso > 0:
        lines.append(
            f'            recProp "ISO" (trySetProp cam #("ISO", "iso", "exposure_iso") {ms_float(iso)}) applied skipped'
        )
    if f_number > 0:
        lines.append(
            f'            recProp "f-number" (trySetProp cam #("f_number", "fnumber") {ms_float(f_number)}) applied skipped'
        )
    if shutter_speed > 0:
        lines.append(
            f'            recProp "shutter speed (1/s)" (trySetProp cam #("shutter_speed", "shutterSpeed") {ms_float(shutter_speed)}) applied skipped'
        )
    if focal_length > 0:
        lines.append(
            f'            recProp "focal length (mm)" (trySetProp cam #("focal_length", "focalLength") {ms_float(focal_length)}) applied skipped'
        )

    maxscript = (
        "(\n"
        "    if VRayPhysicalCamera == undefined then (\n"
        '        "Error: VRayPhysicalCamera is unavailable - V-Ray does not appear to be installed (a standard Physical Camera via create_object is the fallback)"\n'
        "    ) else (\n"
        "        local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        "        local applied = #()\n"
        "        local skipped = #()\n"
        '        local res = ""\n'
        "        try (\n"
        + "\n".join(lines) + "\n"
        '            res = "{\\"name\\":\\"" + (esc cam.name) + "\\",\\"class\\":\\"" + (esc ((classOf cam) as string)) + "\\",\\"applied\\":" + (mcpJArr applied) + ",\\"skipped\\":" + (mcpJArr skipped) + "}"\n'
        "        ) catch (\n"
        '            res = "Error: could not create camera: " + (getCurrentException())\n'
        "        )\n"
        "        res\n"
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript)
    return json_or_passthrough(response.get("result", ""))


@mcp.tool()
def set_vray_camera_exposure(
    name: str,
    iso: float = 0.0,
    f_number: float = 0.0,
    shutter_speed: float = 0.0,
    white_balance_kelvin: float = 0.0,
) -> Any:
    """Adjust the exposure of an existing physical camera by name, using real
    photographic values: iso (film speed), f_number (aperture, e.g. 5.6),
    shutter_speed (1/value seconds, e.g. 125 means 1/125s), and white balance
    as a color temperature in kelvin.

    Only the values you pass (non-zero) are changed. Works with a
    VRayPhysicalCamera and, where property names match, a standard Physical
    Camera; anything the camera does not support is reported under "skipped".
    """
    sets: list[str] = []
    if iso > 0:
        sets.append(
            f'        recProp "ISO" (trySetProp cam #("ISO", "iso", "exposure_iso") {ms_float(iso)}) applied skipped'
        )
    if f_number > 0:
        sets.append(
            f'        recProp "f-number" (trySetProp cam #("f_number", "fnumber") {ms_float(f_number)}) applied skipped'
        )
    if shutter_speed > 0:
        sets.append(
            f'        recProp "shutter speed (1/s)" (trySetProp cam #("shutter_speed", "shutterSpeed") {ms_float(shutter_speed)}) applied skipped'
        )
    if white_balance_kelvin > 0:
        sets.append(
            f'        recProp "white balance (kelvin)" (trySetProp cam #("white_balance_kelvin", "whiteBalance_kelvin") {ms_float(white_balance_kelvin)}) applied skipped'
        )
    if not sets:
        return "Error: pass at least one exposure value (iso, f_number, shutter_speed, white_balance_kelvin)"

    safe = safe_string(name)
    maxscript = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        f'    local cam = getNodeByName "{safe}"\n'
        "    if cam == undefined then (\n"
        f'        "Error: camera not found: {safe}"\n'
        "    ) else (\n"
        "        local applied = #()\n"
        "        local skipped = #()\n"
        + "\n".join(sets) + "\n"
        '        "{\\"name\\":\\"" + (esc cam.name) + "\\",\\"class\\":\\"" + (esc ((classOf cam) as string)) + "\\",\\"applied\\":" + (mcpJArr applied) + ",\\"skipped\\":" + (mcpJArr skipped) + "}"\n'
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript)
    return json_or_passthrough(response.get("result", ""))


# ---------------------------------------------------------------------------
# Render setup
# ---------------------------------------------------------------------------

@mcp.tool()
def set_vray_render_settings(
    width: int = 0,
    height: int = 0,
    output_path: str = "",
    engine: str = "",
    noise_threshold: float = -1.0,
    denoiser: str = "",
) -> Any:
    """Configure V-Ray render output in one call. Only the options you pass
    are changed:

    - width/height: render resolution in pixels.
    - output_path: where renders are saved (the file extension picks the
      format, e.g. .png, .jpg, .exr); saving is switched on automatically.
    - engine: "bucket" or "progressive" image sampling.
    - noise_threshold: target noise level (0.05 rough draft, 0.01 clean);
      applied to every matching sampler property the installed V-Ray has.
    - denoiser: "on" adds/enables the VRayDenoiser render element, "off"
      removes it.

    For the two standard quality bundles use apply_vray_quality_preset
    instead; for any setting not covered here use vray_set_settings. Fails
    with a clear error when V-Ray is not the active production renderer.
    """
    engine = (engine or "").strip().lower()
    denoiser = (denoiser or "").strip().lower()
    if engine and engine not in IMAGE_SAMPLER_CODES:
        return f"Error: unknown engine: {engine!r} (expected 'bucket' or 'progressive')"
    if denoiser and denoiser not in {"on", "off"}:
        return f"Error: denoiser must be 'on' or 'off', not {denoiser!r}"
    if not any([width > 0, height > 0, output_path.strip(), engine, noise_threshold >= 0, denoiser]):
        return "Error: pass at least one setting to change"

    summary, error = _require_vray("change V-Ray render settings")
    if error is not None:
        return error

    lines: list[str] = []
    if width > 0:
        lines.append(f"        renderWidth = {int(width)}")
        lines.append(f'        append applied "render width -> {int(width)}"')
    if height > 0:
        lines.append(f"        renderHeight = {int(height)}")
        lines.append(f'        append applied "render height -> {int(height)}"')
    if output_path.strip():
        path = ms_path(output_path.strip())
        lines.append(f'        rendOutputFilename = "{path}"')
        lines.append("        rendSaveFile = true")
        lines.append(f'        append applied "output file -> {path}"')
    if engine:
        lines.append(
            f'        recProp "engine ({engine})" (trySetProp r #("imageSampler_type") {IMAGE_SAMPLER_CODES[engine]}) applied skipped'
        )
    if noise_threshold >= 0:
        lines.append(
            f'        recProps "noise threshold" (trySetAllProps r #("twoLevel_threshold", "progressive_noiseThreshold") {ms_float(noise_threshold)}) applied skipped'
        )
    if denoiser:
        mode_on = "true" if denoiser == "on" else "false"
        lines.extend(
            [
                "        local mgr = maxOps.GetCurRenderElementMgr()",
                "        if mgr == undefined then (",
                '            append skipped "denoiser (no render element manager)"',
                "        ) else (",
                "            local found = undefined",
                "            for i = 0 to (mgr.NumRenderElements()) - 1 do (",
                "                local el = mgr.GetRenderElement i",
                '                if found == undefined and (findString (toLower ((classOf el) as string)) "denoiser") != undefined do found = el',
                "            )",
                f"            if {mode_on} then (",
                "                if found == undefined then (",
                "                    local cls = undefined",
                "                    for c in RenderElement.classes do (",
                '                        if cls == undefined and (findString (toLower (c as string)) "vraydenoiser") != undefined do cls = c',
                "                    )",
                "                    if cls == undefined then (",
                '                        append skipped "denoiser (VRayDenoiser element not available)"',
                "                    ) else (",
                "                        mgr.AddRenderElement (cls())",
                '                        append applied "denoiser -> added VRayDenoiser"',
                "                    )",
                "                ) else (",
                "                    try (found.enabled = true) catch ()",
                '                    append applied "denoiser -> already present"',
                "                )",
                "            ) else (",
                "                if found != undefined then (",
                "                    mgr.RemoveRenderElement found",
                '                    append applied "denoiser -> removed"',
                "                ) else (",
                '                    append applied "denoiser -> already off"',
                "                )",
                "            )",
                "        )",
            ]
        )

    maxscript = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        "    local r = renderers.current\n"
        "    local applied = #()\n"
        "    local skipped = #()\n"
        '    local res = ""\n'
        "    try (\n"
        + "\n".join(lines) + "\n"
        "        res = " + _applied_skipped_json().strip() + "\n"
        "    ) catch (\n"
        '        res = "Error: could not change render settings: " + (getCurrentException())\n'
        "    )\n"
        "    res\n"
        ")"
    )
    response = client.send_command(maxscript)
    return json_or_passthrough(response.get("result", ""))


@mcp.tool()
def apply_vray_quality_preset(preset: str) -> Any:
    """Apply a documented V-Ray quality preset: "draft" (fast and noisy, for
    look-development iterations) or "production" (clean, for deliverables).

    draft: noise threshold 0.05, bucket max subdivs 8, progressive max
    subdivs 20 with a 2-minute time cap, min shading rate 2, light cache 500.
    production: noise threshold 0.01, bucket max subdivs 24, progressive max
    subdivs 100 with no time cap, min shading rate 6, light cache 1500.

    Each value is applied through the property names the installed V-Ray
    actually has; anything a version does not expose is reported under
    "skipped". Presets do not touch resolution, output path, or the engine
    choice — use set_vray_render_settings for those. Fails with a clear error
    when V-Ray is not the active production renderer.
    """
    key = (preset or "").strip().lower()
    bundle = VRAY_QUALITY_PRESETS.get(key)
    if bundle is None:
        return (
            f"Error: unknown preset: {preset!r} "
            f"(expected one of: {', '.join(VRAY_QUALITY_PRESETS)})"
        )

    summary, error = _require_vray(f"apply the {key} quality preset")
    if error is not None:
        return error

    lines: list[str] = []
    for entry in bundle:
        candidates = "#(" + ", ".join(f'"{safe_string(c)}"' for c in entry["candidates"]) + ")"
        label = safe_string(f"{entry['label']} = {entry['value']}")
        if entry.get("set_all"):
            lines.append(
                f'        recProps "{label}" (trySetAllProps r {candidates} {entry["value"]}) applied skipped'
            )
        else:
            lines.append(
                f'        recProp "{label}" (trySetProp r {candidates} {entry["value"]}) applied skipped'
            )

    maxscript = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        "    local r = renderers.current\n"
        "    local applied = #()\n"
        "    local skipped = #()\n"
        '    local res = ""\n'
        "    try (\n"
        + "\n".join(lines) + "\n"
        "        res = " + _applied_skipped_json().strip() + "\n"
        "    ) catch (\n"
        '        res = "Error: could not apply preset: " + (getCurrentException())\n'
        "    )\n"
        "    res\n"
        ")"
    )
    response = client.send_command(maxscript)
    data = json_or_passthrough(response.get("result", ""))
    if isinstance(data, dict) and "applied" in data:
        data["preset"] = key
        data["message"] = f"Applied the {key} quality preset ({len(data.get('applied', []))} setting(s))."
    return data


# ---------------------------------------------------------------------------
# Render elements
# ---------------------------------------------------------------------------

ELEMENTS_LIST_SCRIPT = """(
    local esc = MCP_Server.escapeJsonString
    local mgr = maxOps.GetCurRenderElementMgr()
    if mgr == undefined then (
        "Error: no render element manager is available"
    ) else (
        local out = ""
        for i = 0 to (mgr.NumRenderElements()) - 1 do (
            local el = mgr.GetRenderElement i
            local nm = ""
            try (nm = el.elementName) catch ()
            local en = "unknown"
            try (en = (el.enabled as string)) catch ()
            if i > 0 do out += ","
            out += "{\\"index\\":" + (i as string) + ",\\"class\\":\\"" + (esc ((classOf el) as string)) + "\\",\\"name\\":\\"" + (esc (nm as string)) + "\\",\\"enabled\\":\\"" + (esc en) + "\\"}"
        )
        "[" + out + "]"
    )
)"""

ELEMENT_CLASSES_SCRIPT = """(
    local esc = MCP_Server.escapeJsonString
    local out = ""
    local classes = RenderElement.classes
    for i = 1 to classes.count do (
        if i > 1 do out += ","
        out += "\\"" + (esc (classes[i] as string)) + "\\""
    )
    "[" + out + "]"
)"""


def _resolve_element_class(requested: str, classes: list[str]) -> tuple[str | None, list[str]]:
    """Match a requested render-element class against the installed classes."""
    token = normalize_class_token(requested)
    if not token:
        return None, []
    normalized = [(cls, normalize_class_token(cls)) for cls in classes]
    for cls, norm in normalized:
        if norm == token:
            return cls, [cls]
    candidates = [cls for cls, norm in normalized if token in norm]
    if len(candidates) == 1:
        return candidates[0], candidates
    if candidates:
        return None, candidates
    return None, property_suggestions(requested, classes)


@mcp.tool()
def vray_render_elements(
    action: str = "list",
    element_class: str = "",
    element_name: str = "",
) -> Any:
    """Manage render elements (the separate passes saved with a render, e.g.
    VRayZDepth, VRayLightingAnalysis, VRayReflection, masks for compositing).

    - action="available": every render-element class the installation offers,
      with the V-Ray ones listed separately — element availability differs
      between V-Ray versions, so check here before adding.
    - action="list": the elements currently active in Render Setup.
    - action="add", element_class="VRayZDepth": add an element; the class
      name is matched case-insensitively against what is really installed,
      and a miss fails with the closest available class names.
    - action="remove": remove by element_class or by element_name (the
      per-element display name from action="list").
    """
    action = (action or "list").strip().lower()
    if action not in {"available", "list", "add", "remove"}:
        return f"Unknown action: {action} (expected available, list, add, or remove)"

    if action == "available":
        response = client.send_command(ELEMENT_CLASSES_SCRIPT)
        data = json_or_passthrough(response.get("result", ""))
        if not isinstance(data, list):
            return data
        classes = [str(c) for c in data]
        vray_classes = [c for c in classes if is_vray_class(c)]
        return {
            "vray_elements": vray_classes,
            "other_elements": [c for c in classes if c not in vray_classes],
            "hint": {"message": 'Add one with vray_render_elements(action="add", element_class=...).'},
        }

    if action == "list":
        response = client.send_command(ELEMENTS_LIST_SCRIPT)
        data = json_or_passthrough(response.get("result", ""))
        if not isinstance(data, list):
            return data
        return {"count": len(data), "elements": data}

    if action == "add":
        if not element_class.strip():
            return "Error: provide element_class when action='add'"
        response = client.send_command(ELEMENT_CLASSES_SCRIPT)
        data = json_or_passthrough(response.get("result", ""))
        if not isinstance(data, list):
            return data
        classes = [str(c) for c in data]
        match, candidates = _resolve_element_class(element_class, classes)
        if match is None:
            return {
                "status": "error",
                "error_type": "UnknownRenderElement",
                "error": (
                    f"No installed render element matches {element_class!r}."
                    + (f" Closest candidates: {', '.join(candidates)}." if candidates else "")
                ),
                "candidates": candidates,
                "hint": {
                    "message": (
                        "Element availability differs between V-Ray versions — use "
                        'vray_render_elements(action="available") for the full list.'
                    ),
                },
            }
        index = classes.index(match) + 1
        add_script = (
            "(\n"
            "    local esc = MCP_Server.escapeJsonString\n"
            "    local classes = RenderElement.classes\n"
            f'    if classes.count < {index} or ((classes[{index}] as string) != "{safe_string(match)}") then (\n'
            '        "Error: the render element list changed - please retry"\n'
            "    ) else (\n"
            "        local mgr = maxOps.GetCurRenderElementMgr()\n"
            "        if mgr == undefined then (\n"
            '            "Error: no render element manager is available"\n'
            "        ) else (\n"
            '            local res = ""\n'
            "            try (\n"
            f"                mgr.AddRenderElement ((classes[{index}])())\n"
            '                res = "{\\"added\\":\\"" + (esc (classes[' + str(index) + '] as string)) + "\\",\\"count\\":" + ((mgr.NumRenderElements()) as string) + "}"\n'
            "            ) catch (\n"
            '                res = "Error: could not add render element: " + (getCurrentException())\n'
            "            )\n"
            "            res\n"
            "        )\n"
            "    )\n"
            ")"
        )
        response = client.send_command(add_script)
        result = json_or_passthrough(response.get("result", ""))
        if isinstance(result, dict) and "added" in result:
            result["message"] = f"Added render element {result['added']}."
        return result

    # action == "remove"
    if not element_class.strip() and not element_name.strip():
        return "Error: provide element_class or element_name when action='remove'"
    response = client.send_command(ELEMENTS_LIST_SCRIPT)
    data = json_or_passthrough(response.get("result", ""))
    if not isinstance(data, list):
        return data
    match_index = None
    matched = None
    for item in data:
        if not isinstance(item, dict) or "index" not in item:
            continue
        cls = str(item.get("class", ""))
        nm = str(item.get("name", ""))
        if element_name.strip() and nm.strip().lower() == element_name.strip().lower():
            match_index, matched = int(item["index"]), item
            break
        if element_class.strip() and normalize_class_token(cls) == normalize_class_token(element_class):
            match_index, matched = int(item["index"]), item
            break
    if match_index is None:
        return {
            "status": "error",
            "error_type": "RenderElementNotFound",
            "error": (
                f"No active render element matches "
                f"{(element_name or element_class)!r}."
            ),
            "active_elements": data,
        }
    expected_class = safe_string(str(matched.get("class", "")))
    remove_script = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        "    local mgr = maxOps.GetCurRenderElementMgr()\n"
        "    if mgr == undefined then (\n"
        '        "Error: no render element manager is available"\n'
        "    ) else (\n"
        f"        local el = mgr.GetRenderElement {match_index}\n"
        f'        if el == undefined or (((classOf el) as string) != "{expected_class}") then (\n'
        '            "Error: the render element list changed - please retry"\n'
        "        ) else (\n"
        '            local res = ""\n'
        "            try (\n"
        "                mgr.RemoveRenderElement el\n"
        '                res = "{\\"removed\\":\\"" + (esc "' + expected_class + '") + "\\",\\"count\\":" + ((mgr.NumRenderElements()) as string) + "}"\n'
        "            ) catch (\n"
        '                res = "Error: could not remove render element: " + (getCurrentException())\n'
        "            )\n"
        "            res\n"
        "        )\n"
        "    )\n"
        ")"
    )
    response = client.send_command(remove_script)
    result = json_or_passthrough(response.get("result", ""))
    if isinstance(result, dict) and "removed" in result:
        result["message"] = f"Removed render element {result['removed']}."
    return result


# ---------------------------------------------------------------------------
# Frame buffer
# ---------------------------------------------------------------------------

@mcp.tool()
def render_vray_frame(
    width: int = 0,
    height: int = 0,
    save_path: str = "",
    return_image: bool = False,
    timeout: int = RENDER_TIMEOUT_DEFAULT,
) -> Any:
    """Render the current view with V-Ray and bring the frame-buffer image
    back so it can be looked at.

    Starts a real production render (leave width/height 0 to use the current
    render-setup resolution — this can take a while at production quality;
    timeout is in seconds). The V-Ray frame buffer result is saved to
    save_path if given (choose the location explicitly), otherwise to the
    connector's temp folder. By default compact file metadata is returned,
    exactly like capture_viewport; pass return_image=True to get the image
    inline for viewing — keep the resolution modest in that case.

    Fails with a clear error when V-Ray is not the active production
    renderer (use vray_status / set_renderer first).
    """
    summary, error = _require_vray("render with V-Ray")
    if error is not None:
        return error

    if save_path.strip():
        capture_path = save_path.strip().replace("\\", "/")
    else:
        capture_path = os.path.join(COMMS_DIR, "vray_frame.png").replace("\\", "/")
    safe_path = safe_string(capture_path)
    dir_line = safe_string(os.path.dirname(capture_path).replace(os.sep, "/"))

    size_clause = ""
    if width > 0:
        size_clause += f" outputWidth:{int(width)}"
    if height > 0:
        size_clause += f" outputHeight:{int(height)}"

    maxscript = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f'    makeDir "{dir_line}" all:true\n'
        f"    local bmp = render{size_clause} vfb:true\n"
        "    if bmp == undefined then (\n"
        '        "Error: render returned no image - check the render settings"\n'
        "    ) else (\n"
        "        local saved = false\n"
        "        if vfbControl != undefined do (\n"
        f'            try (vfbControl #saveimage "{safe_path}"; saved = (doesFileExist "{safe_path}")) catch ()\n'
        "        )\n"
        "        if not saved do (\n"
        f'            bmp.filename = "{safe_path}"\n'
        "            save bmp\n"
        "        )\n"
        '        "{\\"file\\":\\"" + (esc "' + safe_path + '") + "\\",\\"width\\":" + (bmp.width as string) + ",\\"height\\":" + (bmp.height as string) + "}"\n'
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript, timeout=max(30, int(timeout)))
    data = json_or_passthrough(response.get("result", ""))
    if not isinstance(data, dict) or not data.get("file"):
        return data

    mime = "image/png"
    ext = os.path.splitext(str(data["file"]))[1].lower().lstrip(".")
    image_format = "png"
    if ext in {"jpg", "jpeg"}:
        mime, image_format = "image/jpeg", "jpeg"
    return _image_file_result(
        str(data["file"]),
        mime_type=mime,
        width=data.get("width"),
        height=data.get("height"),
        inline=return_image,
        image_format=image_format,
    )
