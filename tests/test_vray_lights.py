import json
import unittest
from unittest.mock import patch

from src.tools import vray_lights


VRAY_CPU = "V_Ray_6_hotfix_3"
SCANLINE = "Default_Scanline_Renderer"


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


def creation_response(
    name="VRayLight001",
    light_class="VRayLight",
    renderer=VRAY_CPU,
    applied=("light type (plane) -> type",),
    skipped=(),
):
    return {
        "result": json.dumps(
            {
                "name": name,
                "class": light_class,
                "renderer": renderer,
                "applied": list(applied),
                "skipped": list(skipped),
            }
        )
    }


class CreateVRayLightTests(unittest.TestCase):
    def test_plane_light_script_and_result(self) -> None:
        fake = FakeClient([creation_response(name="Key Light")])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.create_vray_light(
                "plane",
                name='Key "Light"',
                position=[0, 0, 100],
                multiplier=8.0,
                width=50.0,
                length=30.0,
                invisible=True,
            )
        script = fake.calls[0]["command"]
        self.assertIn("VRayLight()", script)
        self.assertIn('#("type") 0', script)
        self.assertIn('#("multiplier") 8.0', script)
        self.assertIn('#("size_width", "width") 50.0', script)
        self.assertIn('#("size_length", "length") 30.0', script)
        self.assertIn('#("invisible") true', script)
        self.assertIn('lgt.name = "Key \\"Light\\""', script)
        self.assertIn("lgt.pos = [0.0, 0.0, 100.0]", script)
        self.assertIn("isProperty", script)
        self.assertEqual(result["name"], "Key Light")
        self.assertNotIn("warnings", result)

    def test_temperature_wins_over_color(self) -> None:
        fake = FakeClient([creation_response()])
        with patch.object(vray_lights, "client", fake):
            vray_lights.create_vray_light(
                "sphere", temperature=3200.0, color=[255, 0, 0], radius=20.0
            )
        script = fake.calls[0]["command"]
        self.assertIn('#("color_mode") 1', script)
        self.assertIn('#("temperature") 3200.0', script)
        self.assertNotIn("(color 255 0 0)", script)
        self.assertIn('#("size_radius", "radius") 20.0', script)
        self.assertIn('#("type") 2', script)

    def test_color_used_when_no_temperature(self) -> None:
        fake = FakeClient([creation_response()])
        with patch.object(vray_lights, "client", fake):
            vray_lights.create_vray_light("disc", color=[255, 128, 0])
        self.assertIn('(color 255 128 0)', fake.calls[0]["command"])

    def test_inactive_renderer_adds_warning(self) -> None:
        fake = FakeClient([creation_response(renderer=SCANLINE)])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.create_vray_light("plane")
        self.assertIn("warnings", result)
        self.assertIn(SCANLINE, result["warnings"][0])
        self.assertIn("set_renderer", result["warnings"][0])

    def test_unknown_type_fails_without_calling_max(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.create_vray_light("laser")
        self.assertTrue(result.startswith("Error: unknown light_type"))
        self.assertEqual(len(fake.calls), 0)

    def test_mesh_light_requires_mesh_node(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.create_vray_light("mesh")
        self.assertIn("mesh_node", result)
        self.assertEqual(len(fake.calls), 0)

    def test_ies_light_requires_ies_file(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.create_vray_light("ies")
        self.assertIn("ies_file", result)
        self.assertEqual(len(fake.calls), 0)

    def test_sky_environment_only_for_sun(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.create_vray_light("plane", add_sky_environment=True)
        self.assertIn("sun", result)
        self.assertEqual(len(fake.calls), 0)

    def test_sun_with_sky_environment(self) -> None:
        fake = FakeClient([creation_response(light_class="VRaySun")])
        with patch.object(vray_lights, "client", fake):
            vray_lights.create_vray_light(
                "sun",
                position=[100, 100, 300],
                target_position=[0, 0, 0],
                multiplier=0.05,
                add_sky_environment=True,
            )
        script = fake.calls[0]["command"]
        self.assertIn("VRaySun()", script)
        self.assertIn('#("intensity_multiplier", "multiplier") 0.05', script)
        self.assertIn("VRaySky()", script)
        self.assertIn("environmentMap = sky", script)
        self.assertIn("useEnvironmentMap = true", script)
        self.assertIn('#("manual_sun_node", "sun_node")', script)
        self.assertIn("Targetobject pos:[0.0, 0.0, 0.0]", script)

    def test_ies_light_escapes_path(self) -> None:
        fake = FakeClient([creation_response(light_class="VRayIES")])
        with patch.object(vray_lights, "client", fake):
            vray_lights.create_vray_light("ies", ies_file="C:\\ies\\spot.ies")
        script = fake.calls[0]["command"]
        self.assertIn("VRayIES()", script)
        self.assertIn('#("ies_file") "C:/ies/spot.ies"', script)

    def test_mesh_light_looks_up_mesh_object(self) -> None:
        fake = FakeClient([creation_response()])
        with patch.object(vray_lights, "client", fake):
            vray_lights.create_vray_light("mesh", mesh_node="LampShade")
        script = fake.calls[0]["command"]
        self.assertIn('getNodeByName "LampShade"', script)
        self.assertIn('#("mesh_node", "mesh") meshObj', script)
        self.assertIn('#("type") 3', script)


class SetVRayLightTests(unittest.TestCase):
    def test_requires_at_least_one_option(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.set_vray_light("KeyLight")
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)

    def test_edits_use_guarded_candidates(self) -> None:
        fake = FakeClient(
            [creation_response(name="KeyLight", applied=("intensity -> multiplier",))]
        )
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.set_vray_light(
                "KeyLight", multiplier=4.0, invisible=False, enabled=True
            )
        script = fake.calls[0]["command"]
        self.assertIn('getNodeByName "KeyLight"', script)
        self.assertIn('#("multiplier", "intensity_multiplier", "power") 4.0', script)
        self.assertIn('#("invisible") false', script)
        self.assertIn('#("on", "enabled") true', script)
        self.assertEqual(result["applied"], ["intensity -> multiplier"])

    def test_light_not_found_passes_error_through(self) -> None:
        fake = FakeClient([{"result": "Error: light not found: Nope"}])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.set_vray_light("Nope", multiplier=2.0)
        self.assertEqual(result, "Error: light not found: Nope")


class DomeEnvironmentTests(unittest.TestCase):
    def test_requires_hdri_path(self) -> None:
        fake = FakeClient([])
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.setup_vray_dome_environment("   ")
        self.assertTrue(result.startswith("Error:"))
        self.assertEqual(len(fake.calls), 0)

    def test_dome_script_feature_detects_bitmap_class(self) -> None:
        fake = FakeClient(
            [
                {
                    "result": json.dumps(
                        {
                            "name": "Studio Dome",
                            "class": "VRayLight",
                            "map_class": "VRayBitmap",
                            "renderer": VRAY_CPU,
                            "applied": ["HDRI file -> HDRIMapName"],
                            "skipped": [],
                        }
                    )
                }
            ]
        )
        with patch.object(vray_lights, "client", fake):
            result = vray_lights.setup_vray_dome_environment(
                "C:\\hdri\\studio.hdr", name="Studio Dome"
            )
        script = fake.calls[0]["command"]
        self.assertIn("if VRayBitmap != undefined then (mapClass = VRayBitmap)", script)
        self.assertIn("else if VRayHDRI != undefined then (mapClass = VRayHDRI)", script)
        self.assertIn('#("HDRIMapName", "fileName", "filename") "C:/hdri/studio.hdr"', script)
        self.assertIn('#("type") 1', script)
        self.assertIn('#("mapType", "mappingType") 2', script)
        self.assertIn("environmentMap = hd", script)
        self.assertIn("useEnvironmentMap = true", script)
        self.assertEqual(result["map_class"], "VRayBitmap")
        self.assertIn("background", result["message"])

    def test_dome_without_background_assignment(self) -> None:
        fake = FakeClient(
            [
                {
                    "result": json.dumps(
                        {
                            "name": "Dome",
                            "class": "VRayLight",
                            "map_class": "VRayHDRI",
                            "renderer": VRAY_CPU,
                            "applied": [],
                            "skipped": [],
                        }
                    )
                }
            ]
        )
        with patch.object(vray_lights, "client", fake):
            vray_lights.setup_vray_dome_environment(
                "C:/hdri/studio.hdr", use_as_background=False
            )
        self.assertNotIn("environmentMap = hd", fake.calls[0]["command"])


if __name__ == "__main__":
    unittest.main()
