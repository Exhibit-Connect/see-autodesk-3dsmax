import json
import os
import tempfile
import unittest
from unittest.mock import patch

from src.tools import vray_render


VRAY_CPU = "V_Ray_6_hotfix_3"
SCANLINE = "Default_Scanline_Renderer"
DEFAULT_CLASSES = [SCANLINE, VRAY_CPU]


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


def probe_response(renderer=VRAY_CPU, classes=None, props=None):
    return {
        "result": json.dumps(
            {
                "renderer": renderer,
                "renderer_classes": DEFAULT_CLASSES if classes is None else classes,
                "version_probe": "",
                "props": props or [],
            }
        )
    }


def applied_response(applied=(), skipped=()):
    return {
        "result": json.dumps(
            {"renderer": VRAY_CPU, "applied": list(applied), "skipped": list(skipped)}
        )
    }


class QualityPresetTests(unittest.TestCase):
    def test_preset_bundles_are_documented(self) -> None:
        self.assertEqual(set(vray_render.VRAY_QUALITY_PRESETS), {"draft", "production"})
        draft = {e["label"]: e for e in vray_render.VRAY_QUALITY_PRESETS["draft"]}
        production = {e["label"]: e for e in vray_render.VRAY_QUALITY_PRESETS["production"]}
        self.assertEqual(draft["noise threshold"]["value"], "0.05")
        self.assertEqual(production["noise threshold"]["value"], "0.01")
        self.assertTrue(draft["noise threshold"]["set_all"])
        # Every entry must go through name candidates (feature detection).
        for bundle in vray_render.VRAY_QUALITY_PRESETS.values():
            for entry in bundle:
                self.assertTrue(entry["candidates"])

    def test_apply_draft_preset_generates_guarded_sets(self) -> None:
        fake = FakeClient(
            [probe_response(), applied_response(applied=["noise threshold = 0.05 -> twoLevel_threshold"])]
        )
        with patch.object(vray_render, "client", fake):
            result = vray_render.apply_vray_quality_preset("draft")
        script = fake.calls[1]["command"]
        self.assertIn('#("twoLevel_threshold", "progressive_noiseThreshold") 0.05', script)
        self.assertIn("trySetAllProps", script)
        self.assertIn("isProperty", script)
        self.assertEqual(result["preset"], "draft")
        self.assertIn("draft", result["message"])

    def test_unknown_preset_fails_without_calling_max(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_render, "client", fake):
            result = vray_render.apply_vray_quality_preset("ultra")
        self.assertIn("Error: unknown preset", result)
        self.assertIn("draft", result)
        self.assertEqual(len(fake.calls), 0)

    def test_preset_requires_vray_active(self) -> None:
        fake = FakeClient([probe_response(renderer=SCANLINE)])
        with patch.object(vray_render, "client", fake):
            result = vray_render.apply_vray_quality_preset("production")
        self.assertEqual(result["status"], "error")
        self.assertIn("V-Ray is not the active renderer", result["error"])
        self.assertEqual(len(fake.calls), 1)


class RenderSettingsTests(unittest.TestCase):
    def test_engine_codes(self) -> None:
        self.assertEqual(vray_render.IMAGE_SAMPLER_CODES, {"bucket": 0, "progressive": 1})

    def test_bucket_engine_and_resolution(self) -> None:
        fake = FakeClient([probe_response(), applied_response()])
        with patch.object(vray_render, "client", fake):
            vray_render.set_vray_render_settings(width=1920, height=1080, engine="bucket")
        script = fake.calls[1]["command"]
        self.assertIn("renderWidth = 1920", script)
        self.assertIn("renderHeight = 1080", script)
        self.assertIn('#("imageSampler_type") 0', script)

    def test_progressive_engine_and_noise_threshold(self) -> None:
        fake = FakeClient([probe_response(), applied_response()])
        with patch.object(vray_render, "client", fake):
            vray_render.set_vray_render_settings(engine="progressive", noise_threshold=0.02)
        script = fake.calls[1]["command"]
        self.assertIn('#("imageSampler_type") 1', script)
        self.assertIn('#("twoLevel_threshold", "progressive_noiseThreshold") 0.02', script)

    def test_output_path_switches_saving_on(self) -> None:
        fake = FakeClient([probe_response(), applied_response()])
        with patch.object(vray_render, "client", fake):
            vray_render.set_vray_render_settings(output_path="C:\\renders\\booth.png")
        script = fake.calls[1]["command"]
        self.assertIn('rendOutputFilename = "C:/renders/booth.png"', script)
        self.assertIn("rendSaveFile = true", script)

    def test_denoiser_on_adds_element(self) -> None:
        fake = FakeClient([probe_response(), applied_response()])
        with patch.object(vray_render, "client", fake):
            vray_render.set_vray_render_settings(denoiser="on")
        script = fake.calls[1]["command"]
        self.assertIn("vraydenoiser", script)
        self.assertIn("AddRenderElement", script)

    def test_denoiser_off_removes_element(self) -> None:
        fake = FakeClient([probe_response(), applied_response()])
        with patch.object(vray_render, "client", fake):
            vray_render.set_vray_render_settings(denoiser="off")
        self.assertIn("RemoveRenderElement", fake.calls[1]["command"])

    def test_no_options_is_an_error_before_probing(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_render, "client", fake):
            result = vray_render.set_vray_render_settings()
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)

    def test_invalid_engine_rejected(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_render, "client", fake):
            result = vray_render.set_vray_render_settings(engine="warp")
        self.assertIn("unknown engine", result)
        self.assertEqual(len(fake.calls), 0)

    def test_requires_vray_active(self) -> None:
        fake = FakeClient([probe_response(renderer=SCANLINE)])
        with patch.object(vray_render, "client", fake):
            result = vray_render.set_vray_render_settings(width=800)
        self.assertEqual(result["status"], "error")
        self.assertIn(SCANLINE, result["error"])


class RenderElementsTests(unittest.TestCase):
    def test_available_splits_vray_elements(self) -> None:
        fake = FakeClient(
            [{"result": json.dumps(["VRayZDepth", "VRayDenoiser", "Z_Depth"])}]
        )
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="available")
        self.assertEqual(result["vray_elements"], ["VRayZDepth", "VRayDenoiser"])
        self.assertEqual(result["other_elements"], ["Z_Depth"])

    def test_list_returns_active_elements(self) -> None:
        elements = [{"index": 0, "class": "VRayZDepth", "name": "VRayZDepth", "enabled": "true"}]
        fake = FakeClient([{"result": json.dumps(elements)}])
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="list")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["elements"], elements)

    def test_add_matches_class_case_insensitively(self) -> None:
        fake = FakeClient(
            [
                {"result": json.dumps(["VRayZDepth", "VRayDenoiser"])},
                {"result": json.dumps({"added": "VRayZDepth", "count": 1})},
            ]
        )
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="add", element_class="zdepth")
        script = fake.calls[1]["command"]
        self.assertIn("classes[1]", script)
        self.assertIn('"VRayZDepth"', script)
        self.assertIn("AddRenderElement", script)
        self.assertIn("VRayZDepth", result["message"])

    def test_add_unknown_class_suggests_candidates(self) -> None:
        fake = FakeClient([{"result": json.dumps(["VRayZDepth", "VRayDenoiser"])}])
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="add", element_class="VRayZDepht")
        self.assertEqual(result["status"], "error")
        self.assertIn("VRayZDepth", result["candidates"])
        self.assertEqual(len(fake.calls), 1)

    def test_add_requires_element_class(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="add")
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)

    def test_remove_by_class_verifies_index(self) -> None:
        fake = FakeClient(
            [
                {
                    "result": json.dumps(
                        [
                            {"index": 0, "class": "VRayZDepth", "name": "VRayZDepth", "enabled": "true"},
                            {"index": 1, "class": "VRayDenoiser", "name": "VRayDenoiser", "enabled": "true"},
                        ]
                    )
                },
                {"result": json.dumps({"removed": "VRayDenoiser", "count": 1})},
            ]
        )
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="remove", element_class="vraydenoiser")
        script = fake.calls[1]["command"]
        self.assertIn("GetRenderElement 1", script)
        self.assertIn('"VRayDenoiser"', script)
        self.assertIn("RemoveRenderElement", script)
        self.assertIn("Removed", result["message"])

    def test_remove_missing_element_lists_active(self) -> None:
        fake = FakeClient([{"result": json.dumps([])}])
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="remove", element_class="VRayZDepth")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["active_elements"], [])

    def test_unknown_action(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_render, "client", fake):
            result = vray_render.vray_render_elements(action="explode")
        self.assertIn("Unknown action", result)


class RenderFrameTests(unittest.TestCase):
    def _render_ok(self, path, width=640, height=480):
        return {"result": json.dumps({"file": path, "width": width, "height": height})}

    def test_requires_vray_active(self) -> None:
        fake = FakeClient([probe_response(renderer=SCANLINE)])
        with patch.object(vray_render, "client", fake):
            result = vray_render.render_vray_frame()
        self.assertEqual(result["status"], "error")
        self.assertIn("V-Ray is not the active renderer", result["error"])
        self.assertEqual(len(fake.calls), 1)

    def test_render_returns_file_metadata_by_default(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(b"png bytes")
            tmp_path = tmp.name.replace("\\", "/")
        self.addCleanup(lambda: os.path.exists(tmp_path) and os.remove(tmp_path))

        fake = FakeClient([probe_response(), self._render_ok(tmp_path)])
        with patch.object(vray_render, "client", fake):
            result = vray_render.render_vray_frame(
                width=640, height=480, save_path=tmp_path, timeout=120
            )
        script = fake.calls[1]["command"]
        self.assertIn("render outputWidth:640 outputHeight:480 vfb:true", script)
        self.assertIn("vfbControl", script)
        self.assertIn("#saveimage", script)
        self.assertIn(tmp_path, script)
        self.assertEqual(fake.calls[1]["timeout"], 120)
        self.assertEqual(result["type"], "image_file")
        self.assertEqual(result["file"], tmp_path)
        self.assertEqual(result["mime_type"], "image/png")
        self.assertEqual(result["width"], 640)
        self.assertEqual(result["size_bytes"], len(b"png bytes"))

    def test_render_can_return_inline_image(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(b"png bytes")
            tmp_path = tmp.name.replace("\\", "/")
        self.addCleanup(lambda: os.path.exists(tmp_path) and os.remove(tmp_path))

        fake = FakeClient([probe_response(), self._render_ok(tmp_path)])
        with patch.object(vray_render, "client", fake):
            result = vray_render.render_vray_frame(save_path=tmp_path, return_image=True)
        content = result.to_image_content()
        self.assertEqual(content.mimeType, "image/png")
        self.assertTrue(content.data)

    def test_default_path_is_in_comms_dir(self) -> None:
        default_path = os.path.join(vray_render.COMMS_DIR, "vray_frame.png").replace("\\", "/")
        os.makedirs(os.path.dirname(default_path), exist_ok=True)
        with open(default_path, "wb") as f:
            f.write(b"x")
        self.addCleanup(lambda: os.path.exists(default_path) and os.remove(default_path))

        fake = FakeClient([probe_response(), self._render_ok(default_path)])
        with patch.object(vray_render, "client", fake):
            result = vray_render.render_vray_frame()
        script = fake.calls[1]["command"]
        self.assertIn(default_path, script)
        # No explicit size: use the current render-setup resolution.
        self.assertIn("local bmp = render vfb:true", script)
        self.assertEqual(result["file"], default_path)

    def test_render_error_passes_through(self) -> None:
        fake = FakeClient(
            [probe_response(), {"result": "Error: render returned no image - check the render settings"}]
        )
        with patch.object(vray_render, "client", fake):
            result = vray_render.render_vray_frame()
        self.assertTrue(result.startswith("Error:"))


class CameraTests(unittest.TestCase):
    def test_camera_from_viewport_with_exposure(self) -> None:
        fake = FakeClient(
            [
                {
                    "result": json.dumps(
                        {
                            "name": "Cam01",
                            "class": "VRayPhysicalCamera",
                            "applied": ["placed from current viewport"],
                            "skipped": [],
                        }
                    )
                }
            ]
        )
        with patch.object(vray_render, "client", fake):
            result = vray_render.create_vray_camera(
                name="Cam01", from_viewport=True, iso=400.0, f_number=8.0, shutter_speed=60.0
            )
        script = fake.calls[0]["command"]
        self.assertIn("VRayPhysicalCamera()", script)
        self.assertIn("inverse (viewport.getTM())", script)
        self.assertIn('#("ISO", "iso", "exposure_iso") 400.0', script)
        self.assertIn('#("f_number", "fnumber") 8.0', script)
        self.assertIn('#("shutter_speed", "shutterSpeed") 60.0', script)
        self.assertEqual(result["name"], "Cam01")

    def test_camera_with_position_and_target(self) -> None:
        fake = FakeClient(
            [
                {
                    "result": json.dumps(
                        {"name": "Cam02", "class": "VRayPhysicalCamera", "applied": [], "skipped": []}
                    )
                }
            ]
        )
        with patch.object(vray_render, "client", fake):
            vray_render.create_vray_camera(
                name="Cam02", position=[100, -200, 150], target_position=[0, 0, 100]
            )
        script = fake.calls[0]["command"]
        self.assertIn("cam.pos = [100.0, -200.0, 150.0]", script)
        self.assertIn("Targetobject pos:[0.0, 0.0, 100.0]", script)

    def test_exposure_tool_requires_a_value(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_render, "client", fake):
            result = vray_render.set_vray_camera_exposure("Cam01")
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)

    def test_exposure_tool_uses_candidates_and_escapes_name(self) -> None:
        fake = FakeClient(
            [
                {
                    "result": json.dumps(
                        {"name": "Cam 01", "class": "VRayPhysicalCamera", "applied": [], "skipped": []}
                    )
                }
            ]
        )
        with patch.object(vray_render, "client", fake):
            vray_render.set_vray_camera_exposure(
                'Cam "01"', iso=100.0, white_balance_kelvin=6500.0
            )
        script = fake.calls[0]["command"]
        self.assertIn('getNodeByName "Cam \\"01\\""', script)
        self.assertIn('#("ISO", "iso", "exposure_iso") 100.0', script)
        self.assertIn('#("white_balance_kelvin", "whiteBalance_kelvin") 6500.0', script)


if __name__ == "__main__":
    unittest.main()
