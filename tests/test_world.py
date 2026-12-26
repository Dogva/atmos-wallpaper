"""Exercise native GLB rendering, material sampling, independent switches and input bounds."""

import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from atmos_app import agent, gltf, player, scenes
from atmos_app.render import Renderer


def triangle(bad_index=False, projection=None):
    image = io.BytesIO()
    Image.new("RGB", (8, 8), "#18fa51").save(image, format="PNG")
    binary = struct.pack(
        "<9f3H2x2f6f6f",
        -1,
        -1,
        0,
        1,
        -1,
        0,
        0,
        1,
        0,
        0,
        1,
        3 if bad_index else 2,
        0,
        4,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
        1,
        0,
        0.5,
        1,
    )
    data = binary + image.getvalue()
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(data)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": start, "byteLength": size}
            for start, size in [(0, 36), (36, 6), (44, 8), (52, 24), (76, 24), (100, len(image.getvalue()))]
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [-1, -1, 0],
                "max": [1, 1, 0],
            },
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126, "count": 2, "type": "SCALAR"},
            {"bufferView": 3, "componentType": 5126, "count": 2, "type": "VEC3"},
            {"bufferView": 4, "componentType": 5126, "count": 3, "type": "VEC2"},
        ],
        "images": [{"bufferView": 5, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 4}, "indices": 1, "material": 0}]}
        ],
        "scenes": [{"nodes": [0]}],
        "nodes": [{"children": [1]}, {"name": "Kite", "mesh": 0}],
        "animations": [
            {
                "samplers": [{"input": 2, "output": 3}],
                "channels": [{"sampler": 0, "target": {"node": 1, "path": "translation"}}],
            }
        ],
    }
    if projection is not None:
        doc.pop("animations")
        doc["scenes"][0]["extras"] = {"driftProjection": projection}
        doc["cameras"] = [{"type": "perspective", "perspective": {"yfov": 0.85}}]
        doc["nodes"][0]["children"] += [2, 3, 4]
        doc["nodes"].extend(
            [
                {"mesh": 0, "translation": [0, 0, 1]},
                {"mesh": 0, "translation": [0, 0, 2]},
                {"camera": 0, "translation": [0, 1.5, 5]},
            ]
        )
    desc = json.dumps(doc).encode()
    desc += b" " * (-len(desc) % 4)
    data += b"\0" * (-len(data) % 4)
    return (
        struct.pack("<4s4I", b"glTF", 2, 28 + len(data) + len(desc), len(desc), 0x4E4F534A)
        + desc
        + struct.pack("<II", len(data), 0x004E4942)
        + data
    )


def frame(scene, t):
    surface = Renderer(scene, 400, 225).frame(t)
    return bytes(surface.get_data())


class WorldTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.multiple(scenes, HOME=folder, SAVED=folder / "scenes", IMAGES=folder / "images")
        )

    def test_import_material_animation_and_freeze(self):
        path = scenes.HOME / "A kite.glb"
        path.write_bytes(triangle())
        imported = agent.call("import_model", {"path": str(path)})
        path.unlink()
        scene = imported["scene"]
        self.assertFalse(gltf.prepared(scene))
        layer = scene["layers"][0]
        layer.update(clouds=False, fog=False, lights=False)
        self.assertEqual(imported["objects"]["nodes"][1]["name"], "Kite")
        self.assertEqual(agent.call("model_objects", {"model": layer["model"]})["duration"], 4)
        data = frame(scene, 0)
        center = (112 * 400 + 200) * 4
        self.assertGreater(data[center + 1], data[center + 2])
        self.assertNotEqual(data, frame(scene, 2))
        layer["objects"] = {"1": "freeze"}
        self.assertEqual(data, frame(scene, 2))
        layer["objects"] = {"1": "hidden"}
        self.assertNotEqual(data, frame(scene, 0))

    def test_simulations(self):
        scene = gltf.import_scene(scenes.ROOT / "tests/fixtures/lantern-lake.glb")
        layer = scene["layers"][0]
        layer.update(dict.fromkeys(gltf.EFFECTS, False))
        self.assertEqual(scenes.motion(scene), "still")
        base = frame(scene, 2)
        self.assertEqual(base, frame(scene, 8))
        for key in ("water", "wind", "lights", "rain", "clouds", "fog", "fireflies", "drift", "float"):
            with self.subTest(key=key):
                layer[key] = True
                self.assertNotEqual(base, frame(scene, 2))
                self.assertNotEqual(frame(scene, 2), frame(scene, 8))
                layer[key] = False
        with patch.object(player, "update_active"):
            key = scenes.save(scene)
            changed = player.toggle(key, "world.rain", True)["id"]
            self.assertEqual(changed, key)
            self.assertTrue(scenes.read(changed)["layers"][0]["rain"])
            self.assertFalse(layer["rain"])

    def test_animation_behind_an_opaque_world_is_skipped(self):
        scene = gltf.import_scene(scenes.ROOT / "tests/fixtures/lantern-lake.glb")
        scene["aspect"] = 16 / 9
        world = scene["layers"][0]
        world["speed"] = 0
        scene["layers"] = [{"type": "rain"}, {"type": "clock"}, world]
        self.assertEqual(scenes.motion(scene), "still")
        self.assertFalse(Renderer(scene, 400, 225).dynamic)
        world["opacity"] = 0.5
        self.assertEqual(scenes.motion(scene), "animated")
        self.assertEqual(len(Renderer(scene, 400, 225).dynamic), 3)

    def test_desktop_uses_opaque_world_pixels_only_when_they_match(self):
        scene = gltf.import_scene(scenes.ROOT / "tests/fixtures/lantern-lake.glb")
        scene["aspect"] = 16 / 9
        scene["layers"][0]["speed"] = 0.75
        renderer = Renderer(scene, 400, 225)
        self.assertIsNone(renderer.base)
        self.assertIs(renderer.desktop_frame(3), renderer.world.surface)
        self.assertEqual(bytes(renderer.desktop_frame(3).get_data()), bytes(renderer.frame(3).get_data()))
        for width, opacity in [(350, 1), (400, 0.5)]:
            scene["layers"][0]["opacity"] = opacity
            renderer = Renderer(scene, width, 225)
            desktop = renderer.desktop_frame(3)
            self.assertIsNot(desktop, renderer.world.surface)
            self.assertIs(desktop, renderer.desktop_frame(4, desktop))
            self.assertEqual(bytes(desktop.get_data()), bytes(renderer.frame(4).get_data()))

    def test_camera_projection(self):
        data = {
            "version": 1,
            "surfaces": [1, 2, 3],
            "maps": dict.fromkeys(("plate", "sky", "canopy", "mask", "flex", "lamps", "beams"), 0),
            "shift": [0, -0.12],
            "skyEdge": 0.4,
            "lamps": [[0, 2, 1]],
            "exhaust": [[0, 0.1, 0], [1, 0, 0]],
        }
        path = scenes.HOME / "Projected.glb"
        path.write_bytes(triangle(projection=data))
        scene = gltf.import_scene(path)
        layer = scene["layers"][0]
        self.assertIn("exhaust", gltf.controls(layer))
        self.assertNotIn("drift", gltf.controls(layer))
        self.assertTrue(layer["rain"])
        a = Renderer(scene, 400, 225)
        b = Renderer(scene, 320, 180)
        self.assertIs(a.dynamic[0][1].geometry, b.dynamic[0][1].geometry)
        self.assertNotEqual(bytes(a.frame(2).get_data()), bytes(a.frame(14).get_data()))
        layer.update(dict.fromkeys(gltf.controls(layer), False))
        self.assertEqual(scenes.motion(scene), "still")
        self.assertEqual(frame(scene, 0), frame(scene, 10))
        for change in [
            {"shift": [1, 2]},
            {"maps": {"plate": 99}},
            {"surfaces": [1, 2, 4]},
            {"drips": [[0, 0, 0, 1]] * 65},
            {"lamps": [[0, float("nan"), 0]]},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                gltf.parse(triangle(projection={**data, **change}))

    def cycles_model(self):
        # Keep this fixture independent of the user's photographs.
        maps = ("back", "front", "head", "sheen", "mask", "motion", "headAtlas", "streetAtlas")
        data = {
            "version": 4,
            "surfaces": [1, 2, 3],
            "maps": dict.fromkeys(maps, 0),
            "shift": [0, -0.12],
            "skyEdge": 0.4,
            "weather": {"seed": 35, "gusts": 0.61, "wind": -0.1},
            "lamps": [[-1, 3, 1], [1, 3, 1]],
            "beams": [[-1, 0.5, 2], [1, 0.5, 2]],
            "exhaust": [[0, 0.1, 0], [1, 0, 0]],
            "bounds": [[-1, 0, -1], [1, 0.8, 1], [-0.5, 0.8, -0.5], [0.5, 1.4, 0.5]],
            "spots": [[0, -1, 0, 0.6]] * 4,
            "patches": [[[-1, 1, -1], [1, 1, -1], [1, 1, 1], [-1, 1, 1]]] * 5,
        }
        path = scenes.HOME / "Camera.glb"
        path.write_bytes(triangle(projection=data))
        return path, data, maps

    def test_prepared_library_import(self):
        path, data, _ = self.cycles_model()
        scene = gltf.import_scene(path)
        self.assertTrue(gltf.prepared(scene))
        key = scenes.add_prepared(scene)
        self.assertEqual(scenes.add_prepared(gltf.import_scene(path)), key)
        edited = scenes.read(key)
        edited["layers"][0]["rain"] = False
        scenes.save(edited, key)
        fresh = scenes.add_prepared(scene)
        self.assertNotEqual(fresh, key)
        path.unlink()
        self.assertEqual(scenes.read(fresh)["weather"], data["weather"])
        self.assertEqual(scenes.read(key), edited)
        self.assertEqual(scenes.read(fresh), scene)

    def test_legacy_projection_defaults(self):
        path, _, _ = self.cycles_model()
        scene = gltf.import_scene(path)
        old = {
            "name": scene["name"],
            "aspect": scene["aspect"],
            "background": {"colors": ["#263051", "#ed9471"]},
            "layers": [{"type": "world", "model": scene["layers"][0]["model"], "label": "3D environment"}],
        }
        key = scenes.save(old)
        self.assertEqual(scenes.read(key), scene)
        self.assertEqual(scenes.add_prepared(scene), key)
        self.assertEqual(json.loads(scenes.scene_path(key).read_text()), old)
        old["weather"] = {"wind": -0.2}
        scenes.save(old, key)
        self.assertEqual(scenes.read(key), old)

    def test_cycles_projection_import(self):
        path, data, maps = self.cycles_model()
        scene = gltf.import_scene(path)
        self.assertEqual(scene["weather"], data["weather"])
        layer = scene["layers"][0]
        layer.update(dict.fromkeys(gltf.controls(layer), False))
        self.assertEqual(scenes.motion(scene), "still")
        still = frame(scene, 0)
        layer.update(rain=True, lights=True, fog=True)
        self.assertNotEqual(still, frame(scene, 1))
        for missing in ("streetAtlas", "headAtlas"):
            bad = {k: 0 for k in maps if k != missing}
            with self.assertRaises(ValueError):
                gltf.parse(triangle(projection={**data, "maps": bad}))
        path.write_bytes(triangle(projection={**data, "weather": {"gusts": 5}}))
        with self.assertRaises(ValueError):
            gltf.import_scene(path)

    def test_reject_malformed_model(self):
        for invalid in (b"", b"bad file", triangle()[:-10], triangle(True)):
            with self.assertRaises(ValueError):
                gltf.parse(invalid)
