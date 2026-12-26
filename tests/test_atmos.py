import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import cairo
from PIL import Image

from atmos_app import agent, player, scenes
from atmos_app.render import Renderer
from atmos_app.weather import Wind


def render(scene, t=0):
    out = io.BytesIO()
    Renderer(scene, 480, 270).png(out, t)
    return out.getvalue()


class SceneTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        paths = patch.multiple(
            scenes, HOME=self.home, IMAGES=self.home / "images", SAVED=self.home / "scenes"
        )
        paths.start()
        self.addCleanup(paths.stop)
        self.blank = {"name": "Test", "background": {"colors": ["#060e20", "#388561"]}, "layers": []}

    def test_playback_limits_keep_user_preferences(self):
        prefs = scenes.settings()
        self.assertFalse(prefs["low_impact"])
        self.assertEqual(scenes.frame_limit(prefs), 60)
        (self.home / "settings.json").write_text(json.dumps({"low_impact": True, "fps": 24}))
        prefs = scenes.settings()
        self.assertTrue(prefs["low_impact"])
        self.assertEqual(scenes.frame_limit(prefs), 15)
        self.assertEqual(scenes.frame_limit(prefs, battery=True), 10)
        self.assertEqual(scenes.frame_limit({"fps": 8}, battery=True), 8)
        prefs["low_impact"] = False
        self.assertEqual(scenes.frame_limit(prefs, battery=True), 24)
        self.assertEqual(player.render_size(3840, 2160, True), (1920, 1080))
        self.assertEqual(player.render_size(1080, 1920, True), (1080, 1920))
        self.assertEqual(player.render_size(1080, 1920, True, 16 / 9), (608, 1080))
        self.assertEqual(player.render_size(3840, 2160, False), (3840, 2160))
        self.assertEqual(player.render_size(1280, 720, True), (1280, 720))

    def test_power_supply_detection_ignores_peripherals(self):
        supply = self.home / "battery"
        supply.mkdir()
        (supply / "type").write_text("Battery\n")
        (supply / "status").write_text("Discharging\n")
        (supply / "scope").write_text("Device\n")
        self.assertFalse(player.on_battery(self.home))
        (supply / "scope").write_text("System\n")
        self.assertTrue(player.on_battery(self.home))
        (supply / "status").write_text("Charging\n")
        self.assertFalse(player.on_battery(self.home))

    def test_starters_and_modes(self):
        self.assertEqual(set(scenes.library()), {"last-train", "ember-cape", "far-side"})
        self.assertEqual(scenes.settings()["selected"], "last-train")
        self.assertEqual(scenes.image_keys(), ["beacon.jpg", "orbit.jpg", "platform.jpg"])
        self.assertEqual(agent.call("scene_fields", {})["example"], scenes.read("last-train"))
        for key in scenes.STARTERS:
            with self.subTest(key=key):
                scene = scenes.read(key)
                png = render(scene)
                self.assertTrue(png.startswith(b"\x89PNG"))
                if scenes.motion(scene) == "animated":
                    self.assertNotEqual(png, render(scene, 2.4))
        self.assertEqual(render(self.blank), render(self.blank, 50))

    def test_saved_edits_can_use_legacy_art_from_the_local_library(self):
        scenes.IMAGES.mkdir()
        Image.new("RGB", (32, 18), "#274063").save(scenes.IMAGES / "coast.jpg")
        scene = {"name": "Custom coast", "background": {"image": "coast.jpg"}, "layers": []}
        key = scenes.save(scene)
        self.assertEqual(scenes.library()[key], scene)
        self.assertTrue(render(scenes.read(key)).startswith(b"\x89PNG"))
        self.assertNotIn("coast.jpg", scenes.image_keys())

    def test_koi_template_is_independent_of_starters(self):
        from atmos_app import windows_program

        self.assertTrue(windows_program.trusted(scenes.KOI_SOURCE))
        self.assertFalse(windows_program.trusted(scenes.KOI_SOURCE + "# changed"))

    def test_opaque_landscape_reuses_desktop_surface(self):
        scene = scenes.read("last-train")
        scene["layers"].insert(0, {"type": "rain"})
        renderer = Renderer(scene, 320, 180)
        self.assertIsNone(renderer.base)
        source = renderer.dynamic[0][1]
        self.assertIs(renderer.desktop_frame(3), source.surface)
        self.assertEqual(bytes(source.surface.get_data()), bytes(renderer.frame(3).get_data()))
        scene["layers"][1]["speed"] = 0
        self.assertEqual(scenes.motion(scene), "still")
        renderer = Renderer(scene, 320, 180)
        self.assertIs(renderer.desktop_frame(3), renderer.base)
        scene["layers"][1]["visible"] = False
        self.assertEqual(scenes.motion(scene), "animated")

    def test_landscape_controls(self):
        for key in ("ember-cape", "last-train", "far-side"):
            scene = scenes.read(key)
            layer = scene["layers"][0]
            fields = scenes.LANDSCAPES[layer["image"]]
            layer.update(dict.fromkeys(fields, False))
            self.assertEqual(scenes.motion(scene), "still")
            self.assertEqual(render(scene, 2), render(scene, 8))
            for field in fields:
                with self.subTest(scene=key, field=field):
                    layer[field] = True
                    self.assertEqual(scenes.motion(scene), "animated")
                    self.assertNotEqual(render(scene, 2), render(scene, 8))
                    layer[field] = False
            layer.update(dict.fromkeys(fields, True))
            layer["speed"] = 0
            self.assertEqual(render(scene, 2), render(scene, 8))

    def test_station_weather_stays_behind_landmarks(self):
        scene = scenes.read("last-train")
        layer = scene["layers"][0]
        layer.update(lights=False, rain=False, foliage=False, puddles=False)
        sky = (170, 42, 350, 84)
        valleys = [(32, 133, 94, 151), (247, 178, 306, 201), (65, 202, 101, 228)]
        # Mountain, utility pole, lamp and station roof.
        landmarks = [
            (125, 129, 144, 137),
            (414, 56, 420, 94),
            (387, 101, 419, 125),
            (480, 117, 723, 200),
        ]

        def region(frame, box):
            x0, y0, x1, y1 = box
            return b"".join(frame[4 * (800 * y + x0) : 4 * (800 * y + x1)] for y in range(y0, y1))

        for effect, moving, still in [("clouds", [sky], valleys), ("mist", valleys, [sky])]:
            with self.subTest(effect=effect):
                layer.update(clouds=effect == "clouds", mist=effect == "mist")
                renderer = Renderer(scene, 800, 450)
                a, b = (bytes(renderer.frame(t).get_data()) for t in (2, 8))
                for box in moving:
                    first, second = region(a, box), region(b, box)
                    self.assertGreater(sum(abs(i - j) for i, j in zip(first, second)), len(first))
                for box in still + landmarks:
                    self.assertEqual(region(a, box), region(b, box))

    def test_station_lamp_reflections(self):
        scene = scenes.read("last-train")
        scene["layers"][0].update(clouds=False, mist=False, rain=False, foliage=False, puddles=False)
        renderer = Renderer(scene, 800, 450)

        def sample(t):
            frame = renderer.frame(t)
            red = frame.get_data()[2::4]

            def mean(x, y):
                return sum(sum(red[r * 800 + x : r * 800 + x + 30]) for r in range(y, y + 5)) / 150

            # Left tube, platform directly underneath, puddle, and right tube as control.
            return mean(548, 154), mean(548, 283), mean(548, 398), mean(663, 148)

        frames = [sample(i / 8) for i in range(64)]
        bright = frames[0]
        dim = min(frames, key=lambda row: row[0])
        for i in range(3):
            self.assertLess(dim[i], 0.80 * bright[i])
        self.assertGreater(dim[3], 0.80 * bright[3])

    def test_landscape_toggle_only_affects_matching_simulation(self):
        scene = scenes.read("last-train")
        scene["layers"].append({"type": "rain"})
        key = scenes.save(scene)
        self.assertEqual(player.toggle(key, "landscape.rain", False)["updated"], 1)
        landscape, rain = scenes.read(key)["layers"]
        self.assertFalse(landscape["rain"])
        self.assertNotIn("visible", rain)
        with self.assertRaises(ValueError):
            player.toggle(key, "landscape.water", True)
        self.assertEqual(player.toggle(key, "rain", True)["updated"], 2)
        self.assertTrue(scenes.read(key)["layers"][0]["rain"])
        with self.assertRaises(ValueError):
            scenes.validate({**self.blank, "layers": [landscape, landscape]})
        with self.assertRaises(ValueError):
            scenes.validate({**self.blank, "layers": [{"type": "landscape", "image": "unmapped.jpg"}]})

    def test_seeded_weather(self):
        wind = Wind({"weather": {"wind": 0, "gusts": 1}})
        samples = [wind.velocity(i) for i in range(90)]
        self.assertLess(min(samples), -0.5)
        self.assertGreater(max(samples), 0.5)
        self.assertAlmostEqual(wind.distance(27), Wind({"weather": {"wind": 0, "gusts": 1}}).distance(27))
        for kind in ["rain", "clouds", "trees", "fireflies", "birds"]:
            with self.subTest(kind=kind):
                scene = {**self.blank, "layers": [{"type": kind}]}
                first = render(scene, 1)
                self.assertEqual(first, render(scene, 1))
                self.assertNotEqual(first, render(scene, 13))
                scene["layers"][0]["visible"] = False
                self.assertEqual(scenes.motion(scene), "still")
                self.assertEqual(render(scene, 13), render(self.blank))

    def test_showcase_layers(self):
        for kind in ("beacon", "aurora", "meteors", "ripples"):
            with self.subTest(kind=kind):
                layer = {"type": kind}
                scene = scenes.validate({**self.blank, "layers": [layer]})
                animated = render(scene, 0.2)
                self.assertNotEqual(animated, render(self.blank))
                self.assertNotEqual(animated, render(scene, 0.6))
                self.assertEqual(animated, render(scene, 0.2))
                layer["speed"] = 0
                self.assertEqual(scenes.motion(scene), "still")
                self.assertEqual(render(scene), render(scene, 6))
                layer["visible"] = False
                self.assertEqual(render(scene), render(self.blank))

    def test_import_photo_mask_and_toggle(self):
        photo = self.home / "in.png"
        photo.write_bytes(render(self.blank))
        scene = scenes.photo_scene(photo)
        photo.unlink()
        scene["layers"] = [
            {"type": "tint", "opacity": 1, "color": "#ff0000"},
            {"type": "cutout", "points": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]},
        ]
        key = scenes.save(scene)
        masked = cairo.ImageSurface.create_from_png(io.BytesIO(render(scenes.read(key))))
        self.assertNotEqual(bytes(masked.get_data()[:4]), bytes(masked.get_data()[-4:]))
        player.toggle(key, "cutout", False)
        change = scenes.read(key)
        self.assertFalse(change["layers"][1]["visible"])
        self.assertNotEqual(render(change), render(scene))
        self.assertEqual(scenes.save(change, key), key)

    def test_toggling_starter_forks(self):
        copy = player.toggle("last-train", "landscape", False)["id"]
        self.assertNotEqual(copy, "last-train")
        self.assertFalse(scenes.read(copy)["layers"][0]["visible"])
        self.assertNotIn("visible", scenes.read("last-train")["layers"][0])
        with self.assertRaises(ValueError):
            scenes.save(self.blank, "last-train")

    def test_validation(self):
        for bad in [
            {"type": "rain", "count": -1},
            {"type": "rain", "count": 2.4},
            {"type": "glow", "x": float("nan")},
            {"type": "snow", "color": "blue"},
            {"type": "birds", "speed": 20},
            {"type": "off"},
            {"type": "program"},
            {"type": "image", "image": "../other.png"},
            {"type": "clouds", "fake": 10},
        ]:
            with self.subTest(layer=bad), self.assertRaises(ValueError):
                scenes.validate({**self.blank, "layers": [bad]})
        with self.assertRaises(ValueError):
            scenes.read("../other")
        with self.assertRaises(ValueError):
            scenes.validate({**self.blank, "name": "   "})

    def test_mcp_preview_and_validation(self):
        self.assertTrue(agent.call("preview", {"scene": self.blank, "grid": True}).startswith(b"\x89PNG"))
        reply = agent.reply(
            {
                "method": "tools/call",
                "id": 5,
                "params": {"name": "save_scene", "arguments": {"scene": {"name": "oops"}}},
            }
        )
        self.assertTrue(reply["result"]["isError"])
        self.assertIsNone(agent.reply({"method": "notifications/initialized"}))

    def test_cli_pipeline(self):
        def run(*args, stdin=None):
            return subprocess.run(
                [scenes.ROOT / "atmos", *args],
                input=stdin,
                text=True,
                capture_output=True,
                env={**os.environ, "ATMOS_HOME": str(self.home)},
                check=True,
            ).stdout

        key = json.loads(run("save", "-", stdin=json.dumps(self.blank)))["id"]
        self.assertEqual(self.blank, json.loads(run("show", key)))
        run("render", key, self.home / "preview.png", "--grid", "--width", "320", "--height", "180")
        self.assertTrue((self.home / "preview.png").read_bytes().startswith(b"\x89PNG"))

    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap needed for Python layers")
    def test_python_scene(self):
        code = (scenes.ROOT / "examples/koi-pond.py").read_text()
        scene = scenes.program_scene("Koi", code)
        self.assertNotEqual(render(scene), render(scene, 2))
        with self.assertRaisesRegex(ValueError, "SyntaxError"):
            render(scenes.program_scene("Error", "if:"))
        test = "def update(dt, wind): pass\ndef draw(ctx): ctx.set_source_surface(photo); ctx.paint()"
        scene = {**self.blank, "layers": [{"type": "program", "code": test}]}
        self.assertEqual(render(scene), render(self.blank))

    def test_hidden_layers_have_no_side_effects(self):
        bad = deepcopy(self.blank)
        bad["layers"].append({"type": "program", "code": "raise Exception('hidden')", "visible": False})
        self.assertEqual(render(bad), render(self.blank))


if __name__ == "__main__":
    unittest.main()
