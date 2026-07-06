"""V-Ray detection, renderer switching, and full-surface property access.

These tools give complete control over whatever V-Ray version is installed
(V-Ray 5/6/7 on 3ds Max 2023-2027) by feature-detecting everything at
runtime — no version assumptions anywhere:

- vray_status / set_renderer: find out whether V-Ray is installed and active,
  and switch the production renderer.
- vray_get_settings / vray_set_settings: list, read, and write ANY property
  of the current V-Ray renderer (enumerated live via getPropNames), with
  nearest-name suggestions when a property does not exist.
- vray_node_properties: the same generic read/write for any scene object
  (V-Ray lights, cameras, proxies, ...) addressed by node name.
- export_vray_proxy / import_vray_proxy: VRayProxy (.vrmesh) workflows.
"""

from typing import Any

from ..server import mcp, client
from ..coerce import FloatList, StrList
from src.helpers.maxscript import safe_string, safe_value
from ._vray_common import (
    build_get_properties_script,
    build_set_properties_script,
    json_or_passthrough,
    match_renderer_class,
    ms_path,
    ms_point3,
    ms_string_array,
    node_target_block,
    normalize_class_token,
    probe_summary,
    property_suggestions,
    resolve_property_names,
    run_vray_probe,
    unknown_properties_error,
    vray_required_error,
)

RENDERER_TARGET_BLOCK = "local tgt = renderers.current"
MAX_SETTINGS_VALUES_PER_CALL = 200


def _probe() -> tuple[dict[str, Any] | None, Any]:
    """Run the shared V-Ray probe. Returns (summary, error_result); exactly
    one of the two is None."""
    probe = run_vray_probe(client)
    if not isinstance(probe, dict) or "renderer" not in probe:
        return None, probe  # error string/dict from Max: pass through
    return probe_summary(probe), None


@mcp.tool()
def vray_status() -> Any:
    """Check the V-Ray setup: is V-Ray installed, is it the active production
    renderer, which variant (CPU or GPU), and which version if V-Ray reports one.

    Run this before any render-related work. If V-Ray is installed but not
    active, the result tells you to switch with set_renderer(renderer="vray").
    The version is detected at runtime with guarded probes; when V-Ray does not
    expose a version, the renderer class name is reported as a hint instead.
    """
    summary, error = _probe()
    if error is not None:
        return error

    installed = summary["installed"]
    active = summary["active"]
    current = summary["current_renderer"]
    result: dict[str, Any] = {
        "installed": installed,
        "active": active,
        "current_renderer": current,
        "variant": summary["variant"],
        "vray_renderer_classes": summary["vray_renderer_classes"],
        "version": summary["version_probe"],
        "version_hint": (
            current if active else (summary["vray_renderer_classes"][0] if installed else None)
        ),
    }
    if not summary["version_probe"] and installed:
        result["version_note"] = (
            "V-Ray did not report a version number; the renderer class name above "
            "usually contains it."
        )
    if active:
        result["message"] = f"V-Ray is installed and active ({summary['variant']} engine)."
    elif installed:
        result["message"] = (
            f"V-Ray is installed but NOT the active production renderer — current "
            f"renderer is {current}."
        )
        result["hint"] = {
            "how_to_fix": 'Call set_renderer(renderer="vray") to make V-Ray the production renderer.'
        }
    else:
        result["message"] = (
            "V-Ray does not appear to be installed in this 3ds Max (no V-Ray renderer "
            "classes found)."
        )
    return result


@mcp.tool()
def set_renderer(renderer: str) -> Any:
    """Assign the production renderer by name and report the before/after state.

    Accepts friendly names — matching is case/spacing-insensitive against the
    renderers actually installed: "vray" picks the V-Ray CPU renderer,
    "vray gpu" the GPU one; "scanline", "arnold", "corona", or an exact class
    name work too. If the name is ambiguous or unknown, the error lists the
    installed renderers to choose from. Switching renderers resets that
    renderer's settings to its defaults, as it does in the Render Setup dialog.
    """
    summary, error = _probe()
    if error is not None:
        return error

    classes = summary["renderer_classes"]
    current = summary["current_renderer"]
    match, candidates = match_renderer_class(renderer, classes)
    if match is None:
        return {
            "status": "error",
            "error_type": "RendererNotFound",
            "error": (
                f"No installed renderer clearly matches {renderer!r}."
                + (f" Closest candidates: {', '.join(candidates)}." if candidates else "")
            ),
            "current_renderer": current,
            "candidates": candidates,
            "hint": {"available_renderers": classes},
        }
    if normalize_class_token(match) == normalize_class_token(current):
        return {
            "message": f"{match} is already the active production renderer.",
            "before": current,
            "after": current,
        }

    index = classes.index(match) + 1
    maxscript = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        "    local rc = RendererClass.classes\n"
        f'    if rc.count < {index} or ((rc[{index}] as string) != "{safe_string(match)}") then (\n'
        '        "Error: the installed renderer list changed while switching - please retry"\n'
        "    ) else (\n"
        "        local before = ((classOf renderers.current) as string)\n"
        '        local res = ""\n'
        "        try (\n"
        f"            renderers.production = (rc[{index}]())\n"
        "            local after = ((classOf renderers.current) as string)\n"
        '            res = "{\\"before\\":\\"" + (esc before) + "\\",\\"after\\":\\"" + (esc after) + "\\"}"\n'
        "        ) catch (\n"
        '            res = "Error: could not switch renderer: " + (getCurrentException())\n'
        "        )\n"
        "        res\n"
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript)
    data = json_or_passthrough(response.get("result", ""))
    if isinstance(data, dict) and "after" in data:
        data["message"] = f"Switched production renderer: {data.get('before')} -> {data.get('after')}"
    return data


@mcp.tool()
def vray_get_settings(
    names: StrList | None = None,
    property_filter: str = "",
    include_values: bool = True,
    max_results: int = MAX_SETTINGS_VALUES_PER_CALL,
) -> Any:
    """List or read render settings of the current V-Ray renderer.

    This covers the COMPLETE settings surface of whatever V-Ray version is
    installed — property names are enumerated live from the renderer, so
    anything you can change in the Render Setup dialog is reachable here.

    - No arguments: return every available property name (no values).
    - property_filter="noise": return name + current value of every property
      whose name contains "noise" (case-insensitive).
    - names=["imageSampler_type"]: read exactly those properties; a misspelled
      name fails with nearest-name suggestions instead of guessing.

    Fails with a clear error (and how to fix it) when V-Ray is not the active
    production renderer.
    """
    summary, error = _probe()
    if error is not None:
        return error
    if not summary["active"]:
        return vray_required_error(
            summary["current_renderer"],
            summary["vray_renderer_classes"],
            action="read V-Ray render settings",
        )

    props = summary["props"]
    renderer = summary["current_renderer"]
    warnings: list[str] = []

    if names:
        resolved, misses = resolve_property_names(names, props)
        if misses:
            return unknown_properties_error(misses, target_label=f"renderer {renderer}")
        selected = list(resolved.values())
    elif property_filter.strip():
        needle = property_filter.strip().lower()
        selected = [p for p in props if needle in p.lower()]
        if not selected:
            return unknown_properties_error(
                {property_filter: property_suggestions(property_filter, props)},
                target_label=f"renderer {renderer}",
            )
    else:
        return {
            "renderer": renderer,
            "property_count": len(props),
            "properties": props,
            "hint": {
                "message": (
                    "These are all available setting names. Re-call with "
                    "property_filter=... or names=[...] to read current values."
                ),
            },
        }

    max_results = max(1, int(max_results))
    if len(selected) > max_results:
        warnings.append(
            f"{len(selected)} properties matched; returning the first {max_results}. "
            "Narrow the filter or raise max_results."
        )
        selected = selected[:max_results]

    if not include_values:
        result: dict[str, Any] = {"renderer": renderer, "properties": selected}
        if warnings:
            result["warnings"] = warnings
        return result

    script = build_get_properties_script(RENDERER_TARGET_BLOCK, selected)
    response = client.send_command(script)
    data = json_or_passthrough(response.get("result", ""))
    if not isinstance(data, dict):
        return data
    result = {
        "renderer": data.get("class", renderer),
        "settings": {
            str(item.get("name")): item.get("value")
            for item in data.get("props", [])
            if isinstance(item, dict)
        },
    }
    if warnings:
        result["warnings"] = warnings
    return result


@mcp.tool()
def vray_set_settings(settings: dict[str, str]) -> Any:
    """Change render settings on the current V-Ray renderer and report each
    property's before/after value.

    ``settings`` maps property names to new values written as 3ds Max value
    text, for example: {"imageSampler_type": "1", "options_lights": "true",
    "system_regionSize": "48"}. Numbers, true/false, and quoted text are all
    fine. Property names are matched case-insensitively against the installed
    V-Ray's real properties (getPropNames); if any name does not exist, nothing
    is changed and the error lists the nearest available names — property names
    differ between V-Ray versions, so trust the suggestions over memory.

    Fails with a clear error when V-Ray is not the active production renderer.
    """
    if not settings:
        return "Error: provide at least one property in 'settings'"

    summary, error = _probe()
    if error is not None:
        return error
    if not summary["active"]:
        return vray_required_error(
            summary["current_renderer"],
            summary["vray_renderer_classes"],
            action="change V-Ray render settings",
        )

    resolved, misses = resolve_property_names(settings.keys(), summary["props"])
    if misses:
        result = unknown_properties_error(
            misses, target_label=f"renderer {summary['current_renderer']}"
        )
        result["note"] = "No settings were changed."
        return result

    pairs = [(resolved[req], safe_value(str(value))) for req, value in settings.items()]
    script = build_set_properties_script(RENDERER_TARGET_BLOCK, pairs)
    response = client.send_command(script)
    data = json_or_passthrough(response.get("result", ""))
    if not isinstance(data, dict):
        return data

    changes = [c for c in data.get("changes", []) if isinstance(c, dict)]
    failed = [c for c in changes if c.get("error")]
    result = {
        "renderer": data.get("class", summary["current_renderer"]),
        "changes": changes,
        "message": f"Applied {len(changes) - len(failed)} of {len(changes)} setting(s).",
    }
    if failed:
        result["warnings"] = [
            f"{c.get('name')}: {c.get('error')}" for c in failed
        ]
    return result


@mcp.tool()
def vray_node_properties(
    name: str,
    action: str = "list",
    properties: dict[str, str] | None = None,
    names: StrList | None = None,
    property_filter: str = "",
) -> Any:
    """List, read, or write any property of a scene object by node name —
    the generic tool for V-Ray lights, cameras, proxies, and other V-Ray
    scene objects (it works on any object, whichever renderer is active).

    - action="list": all property names the object exposes (optionally
      narrowed with property_filter).
    - action="get": current values, for names=[...] or every property whose
      name contains property_filter.
    - action="set": write the ``properties`` mapping (values as 3ds Max value
      text, e.g. {"multiplier": "8.0", "invisible": "true"}); each write is
      guarded and the before/after values are reported.

    Misspelled property names fail with nearest-name suggestions taken from
    the object's real property list, never guesses.
    """
    action = (action or "list").strip().lower()
    if action not in {"list", "get", "set"}:
        return f"Unknown action: {action} (expected list, get, or set)"

    safe = safe_string(name)
    not_found_raw = f"Error: object not found: {name}"
    not_found = safe_string(not_found_raw)
    probe_script = (
        "(\n"
        "    local esc = MCP_Server.escapeJsonString\n"
        f'    local tgt = getNodeByName "{safe}"\n'
        "    if tgt == undefined then (\n"
        f'        "{not_found}"\n'
        "    ) else (\n"
        '        local pArr = ""\n'
        "        local props = #()\n"
        "        try (props = getPropNames tgt) catch ()\n"
        "        for i = 1 to props.count do (\n"
        '            if i > 1 do pArr += ","\n'
        '            pArr += "\\"" + (esc (props[i] as string)) + "\\""\n'
        "        )\n"
        '        "{\\"class\\":\\"" + (esc ((classOf tgt) as string)) + "\\",\\"props\\":[" + pArr + "]}"\n'
        "    )\n"
        ")"
    )
    response = client.send_command(probe_script)
    data = json_or_passthrough(response.get("result", ""))
    if not isinstance(data, dict) or "props" not in data:
        return data

    node_class = str(data.get("class", ""))
    props = [str(p) for p in data.get("props", [])]
    target_label = f'{node_class} "{name}"'

    if action == "list":
        listed = props
        if property_filter.strip():
            needle = property_filter.strip().lower()
            listed = [p for p in props if needle in p.lower()]
        return {"name": name, "class": node_class, "properties": listed}

    if action == "get":
        if names:
            resolved, misses = resolve_property_names(names, props)
            if misses:
                return unknown_properties_error(misses, target_label=target_label)
            selected = list(resolved.values())
        elif property_filter.strip():
            needle = property_filter.strip().lower()
            selected = [p for p in props if needle in p.lower()]
            if not selected:
                return unknown_properties_error(
                    {property_filter: property_suggestions(property_filter, props)},
                    target_label=target_label,
                )
        else:
            selected = props
        script = build_get_properties_script(
            node_target_block(name), selected, missing_message=not_found_raw
        )
        response = client.send_command(script)
        values = json_or_passthrough(response.get("result", ""))
        if not isinstance(values, dict):
            return values
        return {
            "name": name,
            "class": values.get("class", node_class),
            "values": {
                str(item.get("name")): item.get("value")
                for item in values.get("props", [])
                if isinstance(item, dict)
            },
        }

    # action == "set"
    if not properties:
        return "Error: provide the 'properties' mapping when action='set'"
    resolved, misses = resolve_property_names(properties.keys(), props)
    if misses:
        result = unknown_properties_error(misses, target_label=target_label)
        result["note"] = "No properties were changed."
        return result
    pairs = [(resolved[req], safe_value(str(value))) for req, value in properties.items()]
    script = build_set_properties_script(
        node_target_block(name), pairs, missing_message=not_found_raw
    )
    response = client.send_command(script)
    changed = json_or_passthrough(response.get("result", ""))
    if not isinstance(changed, dict):
        return changed
    changes = [c for c in changed.get("changes", []) if isinstance(c, dict)]
    failed = [c for c in changes if c.get("error")]
    result = {
        "name": name,
        "class": changed.get("class", node_class),
        "changes": changes,
        "message": f"Applied {len(changes) - len(failed)} of {len(changes)} propert(ies).",
    }
    if failed:
        result["warnings"] = [f"{c.get('name')}: {c.get('error')}" for c in failed]
    return result


@mcp.tool()
def export_vray_proxy(
    output_path: str,
    node_names: StrList | None = None,
    animation: bool = False,
    replace_with_proxy: bool = False,
) -> Any:
    """Export objects to a VRayProxy mesh file (.vrmesh) for lightweight reuse.

    Exports the named objects (or the current selection when node_names is
    omitted) to output_path — the .vrmesh extension is added automatically.
    Set replace_with_proxy=True to swap the exported objects for a live
    VRayProxy in the scene in the same step; set animation=True to bake the
    current animation range into the proxy. The file is written only to the
    path you chose. Requires V-Ray to be installed (the exporter ships with
    V-Ray); works whichever renderer is currently active.
    """
    if not output_path.strip():
        return "Error: provide output_path for the .vrmesh file"
    path = output_path.strip().replace("\\", "/")
    if not path.lower().endswith(".vrmesh"):
        path += ".vrmesh"
    safe_path = safe_string(path)

    if node_names:
        collect_block = (
            f"        for n in {ms_string_array(node_names)} do (\n"
            "            local o = getNodeByName n\n"
            "            if o == undefined then (append missing n) else (append nodes o)\n"
            "        )\n"
        )
    else:
        collect_block = "        for o in selection do append nodes o\n"

    maxscript = (
        "(\n"
        "    if vrayMeshExport == undefined then (\n"
        '        "Error: vrayMeshExport is unavailable - V-Ray does not appear to be installed"\n'
        "    ) else (\n"
        "        local nodes = #()\n"
        "        local missing = #()\n"
        + collect_block +
        "        if missing.count > 0 then (\n"
        '            "Error: object not found: " + (missing as string)\n'
        "        ) else if nodes.count == 0 then (\n"
        '            "Error: nothing to export - select objects first or pass node_names"\n'
        "        ) else (\n"
        f'            local outPath = "{safe_path}"\n'
        "            makeDir (getFilenamePath outPath) all:true\n"
        '            local res = ""\n'
        "            try (\n"
        f"                local ok = vrayMeshExport nodes:nodes fileName:outPath autoCreateProxies:{'true' if replace_with_proxy else 'false'} exportMultiple:false animOn:{'true' if animation else 'false'}\n"
        "                if ok then (\n"
        '                    res = "{\\"file\\":\\"" + (MCP_Server.escapeJsonString outPath) + "\\",\\"exported\\":" + (nodes.count as string) + ",\\"replaced_with_proxy\\":' + ("true" if replace_with_proxy else "false") + '}"\n'
        "                ) else (\n"
        '                    res = "Error: V-Ray proxy export reported failure - check the path and objects"\n'
        "                )\n"
        "            ) catch (\n"
        '                res = "Error: V-Ray proxy export failed: " + (getCurrentException())\n'
        "            )\n"
        "            res\n"
        "        )\n"
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript, timeout=300)
    return json_or_passthrough(response.get("result", ""))


@mcp.tool()
def import_vray_proxy(
    file_path: str,
    name: str = "",
    position: FloatList | None = None,
    scale: float = 1.0,
) -> Any:
    """Place a VRayProxy object in the scene from an existing .vrmesh file.

    Creates a VRayProxy node pointing at file_path, optionally naming it,
    positioning it at [x, y, z], and applying a uniform scale. Proxies keep
    the full-detail mesh out of the scene while rendering identically —
    ideal for plants, furniture, and other heavy repeated assets. Requires
    V-Ray to be installed.
    """
    if not file_path.strip():
        return "Error: provide file_path to a .vrmesh file"
    lines = [
        "        local p = VRayProxy()",
        f'        p.fileName = "{ms_path(file_path)}"',
    ]
    if name:
        lines.append(f'        p.name = "{safe_string(name)}"')
    if position is not None:
        lines.append(f"        p.pos = {ms_point3(position)}")
    if scale != 1.0:
        s = float(scale)
        lines.append(f"        p.scale = [{s!r}, {s!r}, {s!r}]")
    body = "\n".join(lines)

    maxscript = (
        "(\n"
        "    if VRayProxy == undefined then (\n"
        '        "Error: VRayProxy is unavailable - V-Ray does not appear to be installed"\n'
        "    ) else (\n"
        "        local res = \"\"\n"
        "        try (\n"
        + body + "\n"
        '            res = "{\\"name\\":\\"" + (MCP_Server.escapeJsonString p.name) + "\\",\\"class\\":\\"" + (MCP_Server.escapeJsonString ((classOf p) as string)) + "\\",\\"file\\":\\"" + (MCP_Server.escapeJsonString p.fileName) + "\\"}"\n'
        "        ) catch (\n"
        '            res = "Error: could not place VRayProxy: " + (getCurrentException())\n'
        "        )\n"
        "        res\n"
        "    )\n"
        ")"
    )
    response = client.send_command(maxscript)
    return json_or_passthrough(response.get("result", ""))
