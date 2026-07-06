"""V-Ray light creation and editing tools.

Curated, designer-friendly wrappers around the V-Ray light classes:
VRayLight (plane / sphere / disc / dome / mesh), VRaySun (with optional
VRaySky environment), VRayIES, and a one-call dome-light + HDRI environment
setup. Everything is feature-detected at runtime: classes are checked for
availability before use, and every optional property is set through
isProperty-guarded candidates so the tools work unchanged across V-Ray
versions with different property names. Properties that could not be applied
are reported back as "skipped", never silently ignored.
"""

from typing import Any

from ..server import mcp, client
from ..coerce import FloatList, IntList
from src.helpers.maxscript import safe_string
from ._vray_common import (
    MS_HELPER_FNS,
    is_vray_class,
    json_or_passthrough,
    ms_bool,
    ms_color,
    ms_float,
    ms_path,
    ms_point3,
)

# VRayLight .type codes (stable across V-Ray versions).
VRAY_LIGHT_TYPE_CODES = {"plane": 0, "dome": 1, "sphere": 2, "mesh": 3, "disc": 4}
VRAY_LIGHT_KINDS = tuple(VRAY_LIGHT_TYPE_CODES) + ("sun", "ies")


def _result_json_line() -> str:
    """MAXScript line producing the standard creation-result JSON."""
    return (
        '        "{\\"name\\":\\"" + (esc lgt.name) + "\\",\\"class\\":\\"" '
        '+ (esc ((classOf lgt) as string)) + "\\",\\"renderer\\":\\"" '
        '+ (esc ((classOf renderers.current) as string)) + "\\",\\"applied\\":" '
        '+ (mcpJArr applied) + ",\\"skipped\\":" + (mcpJArr skipped) + "}"\n'
    )


def _finish_light_result(raw: Any) -> Any:
    """Parse the creation JSON and attach a warning when V-Ray is inactive."""
    data = json_or_passthrough(raw)
    if not isinstance(data, dict) or "renderer" not in data:
        return data
    renderer = str(data.get("renderer", ""))
    if renderer and not is_vray_class(renderer):
        warnings = data.setdefault("warnings", [])
        warnings.append(
            f"V-Ray is not the active production renderer (current: {renderer}) — "
            'this light will not render until you switch with set_renderer(renderer="vray").'
        )
    return data


def _class_guard(class_name: str, body: str) -> str:
    """Wrap a script body in an availability check for a V-Ray class."""
    return (
        "(\n"
        f"    if {class_name} == undefined then (\n"
        f'        "Error: {class_name} is unavailable - V-Ray does not appear to be installed"\n'
        "    ) else (\n"
        "        local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        "        local applied = #()\n"
        "        local skipped = #()\n"
        '        local res = ""\n'
        "        try (\n"
        + body +
        f"            res = {_result_json_line().strip()}\n"
        "        ) catch (\n"
        '            res = "Error: could not create light: " + (getCurrentException())\n'
        "        )\n"
        "        res\n"
        "    )\n"
        ")"
    )


def _target_lines(target_position: FloatList) -> list[str]:
    point = ms_point3(target_position)
    return [
        "            local tset = false",
        f"            try (if lgt.target != undefined do (lgt.target.pos = {point}; tset = true)) catch ()",
        "            if not tset do (",
        f"                try (lgt.target = Targetobject pos:{point}; tset = true) catch ()",
        "            )",
        '            if tset then (append applied "target position") else (append skipped "target position")',
    ]


@mcp.tool()
def create_vray_light(
    light_type: str,
    name: str = "",
    position: FloatList | None = None,
    target_position: FloatList | None = None,
    multiplier: float = 0.0,
    color: IntList | None = None,
    temperature: float = 0.0,
    width: float = 0.0,
    length: float = 0.0,
    radius: float = 0.0,
    invisible: bool = False,
    mesh_node: str = "",
    ies_file: str = "",
    add_sky_environment: bool = False,
) -> Any:
    """Create a V-Ray light: "plane", "sphere", "disc", "dome", or "mesh"
    (a VRayLight), "sun" (VRaySun), or "ies" (VRayIES photometric light).

    Common options: name, position [x, y, z], multiplier (intensity; leave 0
    to keep the default), color [red, green, blue] 0-255, or temperature in
    kelvin (e.g. 3200 warm tungsten, 6500 daylight — overrides color).

    Per type: plane lights take width/length; sphere and disc take radius;
    mesh lights need mesh_node (the object to turn into a light); "ies" needs
    ies_file (path to a .ies photometric file) and aims at target_position;
    "sun" aims at target_position and with add_sky_environment=True also
    creates a linked VRaySky as the scene environment map.

    Options a given V-Ray version does not support are reported under
    "skipped" rather than failing the whole call. Fails clearly when the
    V-Ray light classes are not installed.
    """
    kind = (light_type or "").strip().lower()
    if kind not in VRAY_LIGHT_KINDS:
        return (
            f"Error: unknown light_type: {light_type!r} "
            f"(expected one of: {', '.join(VRAY_LIGHT_KINDS)})"
        )
    if kind == "mesh" and not mesh_node.strip():
        return "Error: mesh lights need mesh_node (the name of the object to use as the light)"
    if kind == "ies" and not ies_file.strip():
        return "Error: IES lights need ies_file (path to a .ies photometric file)"
    if add_sky_environment and kind != "sun":
        return "Error: add_sky_environment only applies to light_type='sun'"

    lines: list[str] = []

    if kind in VRAY_LIGHT_TYPE_CODES:
        if kind == "mesh":
            lines.append(f'            local meshObj = getNodeByName "{safe_string(mesh_node)}"')
            lines.append(
                '            if meshObj == undefined do throw ("mesh object not found: " + "'
                + safe_string(mesh_node) + '")'
            )
        lines.append("            local lgt = VRayLight()")
        lines.append(
            f'            recProp "light type ({kind})" '
            f'(trySetProp lgt #("type") {VRAY_LIGHT_TYPE_CODES[kind]}) applied skipped'
        )
        if kind == "mesh":
            lines.append(
                '            recProp "mesh object" '
                '(trySetProp lgt #("mesh_node", "mesh") meshObj) applied skipped'
            )
        if width > 0:
            lines.append(
                f'            recProp "width" (trySetProp lgt #("size_width", "width") {ms_float(width)}) applied skipped'
            )
        if length > 0:
            lines.append(
                f'            recProp "length" (trySetProp lgt #("size_length", "length") {ms_float(length)}) applied skipped'
            )
        if radius > 0:
            lines.append(
                f'            recProp "radius" (trySetProp lgt #("size_radius", "radius") {ms_float(radius)}) applied skipped'
            )
        if multiplier > 0:
            lines.append(
                f'            recProp "multiplier" (trySetProp lgt #("multiplier") {ms_float(multiplier)}) applied skipped'
            )
        if invisible:
            lines.append(
                '            recProp "invisible" (trySetProp lgt #("invisible") true) applied skipped'
            )
    elif kind == "sun":
        lines.append("            local lgt = VRaySun()")
        if multiplier > 0:
            lines.append(
                f'            recProp "intensity" (trySetProp lgt #("intensity_multiplier", "multiplier") {ms_float(multiplier)}) applied skipped'
            )
    else:  # ies
        lines.append("            local lgt = VRayIES()")
        lines.append(
            f'            recProp "IES file" (trySetProp lgt #("ies_file") "{ms_path(ies_file)}") applied skipped'
        )
        if multiplier > 0:
            lines.append(
                f'            recProp "power" (trySetProp lgt #("power", "multiplier") {ms_float(multiplier)}) applied skipped'
            )

    if temperature > 0:
        lines.append(
            '            recProp "color mode (temperature)" (trySetProp lgt #("color_mode") 1) applied skipped'
        )
        lines.append(
            f'            recProp "temperature" (trySetProp lgt #("temperature") {ms_float(temperature)}) applied skipped'
        )
    elif color is not None:
        lines.append(
            f'            recProp "color" (trySetProp lgt #("color", "filter_color") {ms_color(color)}) applied skipped'
        )

    if name:
        lines.append(f'            lgt.name = "{safe_string(name)}"')
    if position is not None:
        lines.append(f"            lgt.pos = {ms_point3(position)}")
    if target_position is not None and kind in {"sun", "ies"}:
        lines.extend(_target_lines(target_position))

    if add_sky_environment:
        lines.extend(
            [
                "            if VRaySky == undefined then (",
                '                append skipped "sky environment (VRaySky unavailable)"',
                "            ) else (",
                "                local sky = VRaySky()",
                '                trySetAllProps sky #("manual_sun_on") true',
                '                recProp "sky sun link" (trySetProp sky #("manual_sun_node", "sun_node") lgt) applied skipped',
                "                environmentMap = sky",
                "                useEnvironmentMap = true",
                '                append applied "environment map -> VRaySky"',
                "            )",
            ]
        )

    root_class = {"sun": "VRaySun", "ies": "VRayIES"}.get(kind, "VRayLight")
    maxscript = _class_guard(root_class, "\n".join(lines) + "\n")
    response = client.send_command(maxscript)
    return _finish_light_result(response.get("result", ""))


@mcp.tool()
def set_vray_light(
    name: str,
    multiplier: float | None = None,
    color: IntList | None = None,
    temperature: float | None = None,
    invisible: bool | None = None,
    enabled: bool | None = None,
) -> Any:
    """Edit an existing V-Ray light by name: intensity (multiplier / sun
    intensity / IES power), color [red, green, blue] 0-255, color temperature
    in kelvin, invisible on/off, and enabled on/off.

    Only the options you pass are changed. Property names are tried against
    what the light actually supports (they differ per light type and V-Ray
    version); anything the light does not support comes back under "skipped".
    For settings not covered here, use vray_node_properties on the same light.
    """
    sets: list[str] = []
    if multiplier is not None:
        sets.append(
            f'        recProp "intensity" (trySetProp lgt #("multiplier", "intensity_multiplier", "power") {ms_float(multiplier)}) applied skipped'
        )
    if temperature is not None:
        sets.append(
            '        recProp "color mode (temperature)" (trySetProp lgt #("color_mode") 1) applied skipped'
        )
        sets.append(
            f'        recProp "temperature" (trySetProp lgt #("temperature") {ms_float(temperature)}) applied skipped'
        )
    elif color is not None:
        sets.append(
            f'        recProp "color" (trySetProp lgt #("color", "filter_color") {ms_color(color)}) applied skipped'
        )
    if invisible is not None:
        sets.append(
            f'        recProp "invisible" (trySetProp lgt #("invisible") {ms_bool(invisible)}) applied skipped'
        )
    if enabled is not None:
        sets.append(
            f'        recProp "enabled" (trySetProp lgt #("on", "enabled") {ms_bool(enabled)}) applied skipped'
        )
    if not sets:
        return "Error: pass at least one option to change (multiplier, color, temperature, invisible, enabled)"

    safe = safe_string(name)
    maxscript = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        f'    local lgt = getNodeByName "{safe}"\n'
        "    if lgt == undefined then (\n"
        f'        "Error: light not found: {safe}"\n'
        "    ) else (\n"
        "        local applied = #()\n"
        "        local skipped = #()\n"
        + "\n".join(sets) + "\n"
        + _result_json_line()
        + "    )\n"
        ")"
    )
    response = client.send_command(maxscript)
    return _finish_light_result(response.get("result", ""))


@mcp.tool()
def setup_vray_dome_environment(
    hdri_path: str,
    name: str = "VRayDomeLight",
    multiplier: float = 1.0,
    spherical: bool = True,
    use_as_background: bool = True,
) -> Any:
    """One-call image-based lighting: create a V-Ray dome light with an HDRI
    texture and (optionally) use the same HDRI as the scene background.

    Loads hdri_path into a V-Ray bitmap texture (VRayBitmap on newer V-Ray,
    VRayHDRI on older — detected automatically), maps it spherically, plugs it
    into a new dome VRayLight, and when use_as_background=True also assigns it
    as the environment map so it shows behind the scene. multiplier scales the
    light's brightness. Reports any option the installed V-Ray does not
    support under "skipped".
    """
    if not hdri_path.strip():
        return "Error: provide hdri_path to an HDR/EXR environment image"

    body_lines = [
        "            local hd = mapClass()",
        f'            recProp "HDRI file" (trySetProp hd #("HDRIMapName", "fileName", "filename") "{ms_path(hdri_path)}") applied skipped',
    ]
    if spherical:
        body_lines.append(
            '            recProp "spherical mapping" (trySetProp hd #("mapType", "mappingType") 2) applied skipped'
        )
    body_lines.extend(
        [
            "            local lgt = VRayLight()",
            '            recProp "light type (dome)" (trySetProp lgt #("type") 1) applied skipped',
            f'            lgt.name = "{safe_string(name)}"',
            '            recProp "dome texture" (trySetProp lgt #("texmap", "tex") hd) applied skipped',
            '            recProp "use texture" (trySetProp lgt #("texmap_on", "tex_on", "use_texture") true) applied skipped',
        ]
    )
    if spherical:
        body_lines.append(
            '            recProp "full spherical dome" (trySetProp lgt #("dome_spherical") true) applied skipped'
        )
    if multiplier != 1.0:
        body_lines.append(
            f'            recProp "multiplier" (trySetProp lgt #("multiplier") {ms_float(multiplier)}) applied skipped'
        )
    if use_as_background:
        body_lines.extend(
            [
                "            environmentMap = hd",
                "            useEnvironmentMap = true",
                '            append applied "environment map -> HDRI"',
            ]
        )

    maxscript = (
        "(\n"
        "    if VRayLight == undefined then (\n"
        '        "Error: VRayLight is unavailable - V-Ray does not appear to be installed"\n'
        "    ) else (\n"
        "        local esc = MCP_Server.escapeJsonString\n"
        f"    {MS_HELPER_FNS}\n"
        "        local mapClass = undefined\n"
        "        if VRayBitmap != undefined then (mapClass = VRayBitmap)\n"
        "        else if VRayHDRI != undefined then (mapClass = VRayHDRI)\n"
        "        if mapClass == undefined then (\n"
        '            "Error: neither VRayBitmap nor VRayHDRI is available - cannot load the HDRI"\n'
        "        ) else (\n"
        "            local applied = #()\n"
        "            local skipped = #()\n"
        '            local res = ""\n'
        "            try (\n"
        + "\n".join("    " + line for line in body_lines) + "\n"
        '                res = "{\\"name\\":\\"" + (esc lgt.name) + "\\",\\"class\\":\\"" + (esc ((classOf lgt) as string)) + "\\",\\"map_class\\":\\"" + (esc ((classOf hd) as string)) + "\\",\\"renderer\\":\\"" + (esc ((classOf renderers.current) as string)) + "\\",\\"applied\\":" + (mcpJArr applied) + ",\\"skipped\\":" + (mcpJArr skipped) + "}"\n'
        "            ) catch (\n"
        '                res = "Error: could not set up the dome environment: " + (getCurrentException())\n'
        "            )\n"
        "            res\n"
        "        )\n"
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript)
    result = _finish_light_result(response.get("result", ""))
    if isinstance(result, dict) and "name" in result:
        result["message"] = (
            f"Dome light '{result['name']}' created with HDRI"
            + (" and set as the scene background." if use_as_background else ".")
        )
    return result
