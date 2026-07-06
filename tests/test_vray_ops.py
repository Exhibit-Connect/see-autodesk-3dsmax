import json
import unittest
from unittest.mock import patch

from src.server import SPECIALTY_TOOL_MODULES
from src.tools import vray_ops
from src.tools.execute import _suggest_tools


VRAY_CPU = "V_Ray_6_hotfix_3"
VRAY_GPU = "V_Ray_GPU_6_hotfix_3"
SCANLINE = "Default_Scanline_Renderer"
DEFAULT_CLASSES = [SCANLINE, "Quicksilver_Hardware_Renderer", VRAY_CPU, VRAY_GPU]


class FakeClient:
    native_available = False

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def send_command(self, command, cmd_type="maxscript", timeout=None):
        self.calls.append({"command": command, "cmd_type": cmd_type, "timeout": timeout})
        if not self.responses:
            raise AssertionError("unexpected extra send_command call")
        return self.responses.pop(0)


def probe_response(renderer=VRAY_CPU, classes=None, props=None, version=""):
    return {
        "result": json.dumps(
            {
                "renderer": renderer,
                "renderer_classes": DEFAULT_CLASSES if classes is None else classes,
                "version_probe": version,
                "props": props or [],
            }
        )
    }


class VRayStatusTests(unittest.TestCase):
    def test_active_cpu_vray(self) -> None:
        fake = FakeClient([probe_response(version="6.20.06")])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_status()
        self.assertTrue(result["installed"])
        self.assertTrue(result["active"])
        self.assertEqual(result["variant"], "CPU")
        self.assertEqual(result["version"], "6.20.06")
        self.assertIn("active", result["message"])

    def test_active_gpu_variant(self) -> None:
        fake = FakeClient([probe_response(renderer=VRAY_GPU)])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_status()
        self.assertEqual(result["variant"], "GPU")

    def test_installed_but_inactive_reports_current_renderer_and_fix(self) -> None:
        fake = FakeClient([probe_response(renderer=SCANLINE)])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_status()
        self.assertTrue(result["installed"])
        self.assertFalse(result["active"])
        self.assertIn(SCANLINE, result["message"])
        self.assertIn("set_renderer", result["hint"]["how_to_fix"])

    def test_not_installed(self) -> None:
        fake = FakeClient(
            [probe_response(renderer=SCANLINE, classes=[SCANLINE, "Arnold"])]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_status()
        self.assertFalse(result["installed"])
        self.assertIsNone(result["variant"])
        self.assertIn("not appear to be installed", result["message"])

    def test_missing_version_probe_reports_class_hint(self) -> None:
        fake = FakeClient([probe_response()])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_status()
        self.assertIsNone(result["version"])
        self.assertEqual(result["version_hint"], VRAY_CPU)


class SetRendererTests(unittest.TestCase):
    def test_vray_token_prefers_cpu_class(self) -> None:
        fake = FakeClient(
            [
                probe_response(renderer=SCANLINE),
                {"result": json.dumps({"before": SCANLINE, "after": VRAY_CPU})},
            ]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.set_renderer("vray")
        script = fake.calls[1]["command"]
        self.assertIn("rc[3]", script)  # CPU class index in DEFAULT_CLASSES
        self.assertIn(VRAY_CPU, script)
        self.assertIn("renderers.production", script)
        self.assertIn(VRAY_CPU, result["message"])

    def test_vray_gpu_token_picks_gpu_class(self) -> None:
        fake = FakeClient(
            [
                probe_response(renderer=SCANLINE),
                {"result": json.dumps({"before": SCANLINE, "after": VRAY_GPU})},
            ]
        )
        with patch.object(vray_ops, "client", fake):
            vray_ops.set_renderer("vray gpu")
        self.assertIn("rc[4]", fake.calls[1]["command"])

    def test_unknown_renderer_lists_installed_ones(self) -> None:
        fake = FakeClient([probe_response(renderer=SCANLINE)])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.set_renderer("octane")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["hint"]["available_renderers"], DEFAULT_CLASSES)
        self.assertEqual(len(fake.calls), 1)  # no mutation attempted

    def test_already_active_short_circuits(self) -> None:
        fake = FakeClient([probe_response(renderer=VRAY_CPU)])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.set_renderer("vray")
        self.assertIn("already", result["message"])
        self.assertEqual(len(fake.calls), 1)


class VRayGetSettingsTests(unittest.TestCase):
    def test_requires_vray_active(self) -> None:
        fake = FakeClient([probe_response(renderer=SCANLINE)])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_get_settings(names=["imageSampler_type"])
        self.assertEqual(result["status"], "error")
        self.assertIn("V-Ray is not the active renderer", result["error"])
        self.assertIn(SCANLINE, result["error"])
        self.assertIn("set_renderer", result["hint"]["how_to_fix"])
        self.assertEqual(len(fake.calls), 1)

    def test_names_resolve_case_insensitively(self) -> None:
        fake = FakeClient(
            [
                probe_response(props=["imageSampler_type", "options_lights"]),
                {
                    "result": json.dumps(
                        {
                            "class": VRAY_CPU,
                            "props": [{"name": "imageSampler_type", "value": "1"}],
                        }
                    )
                },
            ]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_get_settings(names=["IMAGESAMPLER_TYPE"])
        self.assertIn('"imageSampler_type"', fake.calls[1]["command"])
        self.assertEqual(result["settings"], {"imageSampler_type": "1"})

    def test_unknown_name_returns_fuzzy_suggestions(self) -> None:
        fake = FakeClient(
            [
                probe_response(
                    props=["progressive_noiseThreshold", "twoLevel_threshold", "options_lights"]
                )
            ]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_get_settings(names=["noiseThreshold"])
        self.assertEqual(result["status"], "error")
        self.assertIn(
            "progressive_noiseThreshold", result["unknown_properties"]["noiseThreshold"]
        )
        self.assertEqual(len(fake.calls), 1)

    def test_no_arguments_lists_all_property_names(self) -> None:
        props = ["a_prop", "b_prop"]
        fake = FakeClient([probe_response(props=props)])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_get_settings()
        self.assertEqual(result["property_count"], 2)
        self.assertEqual(result["properties"], props)
        self.assertEqual(len(fake.calls), 1)

    def test_filter_matches_substring(self) -> None:
        fake = FakeClient(
            [
                probe_response(props=["progressive_noiseThreshold", "options_lights"]),
                {
                    "result": json.dumps(
                        {
                            "class": VRAY_CPU,
                            "props": [
                                {"name": "progressive_noiseThreshold", "value": "0.01"}
                            ],
                        }
                    )
                },
            ]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_get_settings(property_filter="noise")
        self.assertEqual(result["settings"]["progressive_noiseThreshold"], "0.01")


class VRaySetSettingsTests(unittest.TestCase):
    def test_set_generates_guarded_script_and_reports_changes(self) -> None:
        fake = FakeClient(
            [
                probe_response(props=["imageSampler_type"]),
                {
                    "result": json.dumps(
                        {
                            "class": VRAY_CPU,
                            "changes": [
                                {
                                    "name": "imageSampler_type",
                                    "before": "0",
                                    "after": "1",
                                    "error": "",
                                }
                            ],
                        }
                    )
                },
            ]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_set_settings({"imagesampler_type": "1"})
        script = fake.calls[1]["command"]
        self.assertIn("isProperty tgt pn", script)
        self.assertIn("setProperty tgt pn (1)", script)
        self.assertIn('"imageSampler_type"', script)
        self.assertEqual(result["changes"][0]["after"], "1")
        self.assertIn("Applied 1 of 1", result["message"])

    def test_unknown_property_changes_nothing(self) -> None:
        fake = FakeClient([probe_response(props=["twoLevel_threshold"])])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_set_settings({"treshold": "0.01"})
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["note"], "No settings were changed.")
        self.assertIn("twoLevel_threshold", result["unknown_properties"]["treshold"])
        self.assertEqual(len(fake.calls), 1)

    def test_windows_path_value_becomes_verbatim_string(self) -> None:
        fake = FakeClient(
            [
                probe_response(props=["system_rawFileName"]),
                {"result": json.dumps({"class": VRAY_CPU, "changes": []})},
            ]
        )
        with patch.object(vray_ops, "client", fake):
            vray_ops.vray_set_settings({"system_rawFileName": '"C:\\renders\\out.exr"'})
        self.assertIn('(@"C:\\renders\\out.exr")', fake.calls[1]["command"])

    def test_empty_settings_is_an_error(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_set_settings({})
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)


class VRayNodePropertiesTests(unittest.TestCase):
    def _node_probe(self, node_class="VRayLight", props=("multiplier", "invisible")):
        return {
            "result": json.dumps({"class": node_class, "props": list(props)})
        }

    def test_list_returns_class_and_properties(self) -> None:
        fake = FakeClient([self._node_probe()])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_node_properties("KeyLight")
        self.assertEqual(result["class"], "VRayLight")
        self.assertEqual(result["properties"], ["multiplier", "invisible"])

    def test_node_name_with_quotes_is_escaped(self) -> None:
        fake = FakeClient([self._node_probe()])
        with patch.object(vray_ops, "client", fake):
            vray_ops.vray_node_properties('Key "A" Light')
        self.assertIn('getNodeByName "Key \\"A\\" Light"', fake.calls[0]["command"])

    def test_missing_node_passes_through_error(self) -> None:
        fake = FakeClient([{"result": "Error: object not found: Nope"}])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_node_properties("Nope")
        self.assertEqual(result, "Error: object not found: Nope")

    def test_set_resolves_and_guards(self) -> None:
        fake = FakeClient(
            [
                self._node_probe(),
                {
                    "result": json.dumps(
                        {
                            "class": "VRayLight",
                            "changes": [
                                {"name": "multiplier", "before": "1.0", "after": "8.0", "error": ""}
                            ],
                        }
                    )
                },
            ]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_node_properties(
                "KeyLight", action="set", properties={"MULTIPLIER": "8.0"}
            )
        script = fake.calls[1]["command"]
        self.assertIn('("multiplier" as name)', script)
        self.assertIn("isProperty tgt pn", script)
        self.assertEqual(result["changes"][0]["after"], "8.0")

    def test_set_with_unknown_property_suggests_and_aborts(self) -> None:
        fake = FakeClient([self._node_probe(props=("multiplier",))])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_node_properties(
                "KeyLight", action="set", properties={"multiplyer": "2"}
            )
        self.assertEqual(result["status"], "error")
        self.assertIn("multiplier", result["unknown_properties"]["multiplyer"])
        self.assertEqual(len(fake.calls), 1)

    def test_unknown_action(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.vray_node_properties("KeyLight", action="frobnicate")
        self.assertIn("Unknown action", result)


class VRayProxyTests(unittest.TestCase):
    def test_export_appends_extension_and_escapes_names(self) -> None:
        fake = FakeClient([{"result": json.dumps({"file": "C:/proxies/tree.vrmesh", "exported": 1, "replaced_with_proxy": False})}])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.export_vray_proxy(
                "C:\\proxies\\tree", node_names=['Tree "A"']
            )
        script = fake.calls[0]["command"]
        self.assertIn("vrayMeshExport", script)
        self.assertIn('"C:/proxies/tree.vrmesh"', script)
        self.assertIn('"Tree \\"A\\""', script)
        self.assertIn("autoCreateProxies:false", script)
        self.assertEqual(result["exported"], 1)

    def test_export_without_names_uses_selection(self) -> None:
        fake = FakeClient([{"result": "Error: nothing to export - select objects first or pass node_names"}])
        with patch.object(vray_ops, "client", fake):
            vray_ops.export_vray_proxy("C:/proxies/thing.vrmesh")
        self.assertIn("for o in selection do append nodes o", fake.calls[0]["command"])

    def test_export_requires_path(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.export_vray_proxy("  ")
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)

    def test_import_places_proxy(self) -> None:
        fake = FakeClient(
            [{"result": json.dumps({"name": "Tree01", "class": "VRayProxy", "file": "C:/proxies/tree.vrmesh"})}]
        )
        with patch.object(vray_ops, "client", fake):
            result = vray_ops.import_vray_proxy(
                "C:\\proxies\\tree.vrmesh", name="Tree01", position=[10, 20, 0]
            )
        script = fake.calls[0]["command"]
        self.assertIn("VRayProxy()", script)
        self.assertIn('p.fileName = "C:/proxies/tree.vrmesh"', script)
        self.assertIn("p.pos = [10.0, 20.0, 0.0]", script)
        self.assertEqual(result["name"], "Tree01")


class VRayRegistrationAndHintTests(unittest.TestCase):
    def test_vray_modules_registered_in_default_profile(self) -> None:
        for module in ("vray_ops", "vray_lights", "vray_render"):
            self.assertIn(module, SPECIALTY_TOOL_MODULES)

    def test_execute_maxscript_suggests_vray_tools(self) -> None:
        self.assertIn("create_vray_light", _suggest_tools("VRayLight type:1"))
        self.assertIn("set_renderer", _suggest_tools("renderers.current = V_Ray_6_hotfix_3()"))
        self.assertIn("render_vray_frame", _suggest_tools('vfbControl #saveimage "x.png"'))
        self.assertIn("export_vray_proxy", _suggest_tools("vrayMeshExport nodes:sel"))
        self.assertIn(
            "vray_set_settings", _suggest_tools("renderers.current.progressive_noiseThreshold = 0.01")
        )
        self.assertIn(
            "vray_render_elements",
            _suggest_tools("(maxOps.GetCurRenderElementMgr()).AddRenderElement (VRayZDepth())"),
        )


if __name__ == "__main__":
    unittest.main()
