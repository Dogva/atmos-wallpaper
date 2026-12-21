"""Use only a private Xvfb display for integration tests."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from atmos_app import scenes


@unittest.skipUnless(shutil.which("Xvfb"), "install xvfb for desktop integration")
class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        server = subprocess.Popen(
            ["Xvfb", "-displayfd", "1", "-screen", "0", "1470x970x24", "-noreset", "-nolisten", "tcp"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )

        def finish():
            server.terminate()
            server.wait(timeout=4)
            server.stdout.close()

        self.addCleanup(finish)
        number = server.stdout.readline().strip()
        self.assertTrue(number.isdigit())
        self.env = {
            **os.environ,
            "DISPLAY": ":" + number,
            "XDG_SESSION_TYPE": "x11",
            "GDK_BACKEND": "x11",
            "ATMOS_HOME": temp.name,
            "NO_AT_BRIDGE": "1",
        }

    def cli(self, *args):
        result = subprocess.check_output([scenes.ROOT / "atmos", *args], env=self.env, timeout=10)
        return json.loads(result)

    def test_playback(self):
        try:
            self.assertEqual(self.cli("apply", "windward")["state"], "playing")
            self.assertEqual(self.cli("pause")["state"], "paused")
            self.assertEqual(self.cli("resume")["state"], "playing")
            self.assertEqual(self.cli("apply", "solar-drift")["motion"], "still")
            self.assertEqual(self.cli("status")["id"], "solar-drift")
        finally:
            self.assertEqual(self.cli("stop")["state"], "stopped")

    @unittest.skipUnless(shutil.which("xprop"), "install x11-utils to inspect window hints")
    def test_wallpaper_uses_desktop_layer_without_below_hint(self):
        try:
            self.cli("apply", "solar-drift")
            hints = subprocess.check_output(
                ["xprop", "-name", "Atmos wallpaper", "_NET_WM_WINDOW_TYPE", "_NET_WM_STATE"],
                env=self.env,
                text=True,
                timeout=5,
            )
            self.assertIn("_NET_WM_WINDOW_TYPE_DESKTOP", hints)
            self.assertNotIn("_NET_WM_STATE_BELOW", hints)
        finally:
            self.cli("stop")

    def test_editor(self):
        subprocess.run(
            [sys.executable, "-c", UI_TEST], cwd=scenes.ROOT, env=self.env, timeout=15, check=True
        )

    def test_landscape_playback(self):
        try:
            for key in ("last-train", "ember-cape", "far-side"):
                self.assertEqual(self.cli("apply", key)["motion"], "animated")
                self.assertEqual(self.cli("status")["id"], key)
            saved = self.cli("toggle", "far-side", "landscape.mist", "off")["id"]
            self.assertEqual(self.cli("status")["id"], saved)
            self.cli("toggle", saved, "clouds", "off")
            self.assertEqual(self.cli("status")["motion"], "still")
        finally:
            self.cli("stop")

    def test_wallpaper_import(self):
        subprocess.run(
            [sys.executable, "-c", IMPORT_TEST], cwd=scenes.ROOT, env=self.env, timeout=15, check=True
        )


IMPORT_TEST = """
from types import SimpleNamespace
from unittest.mock import patch
from atmos_app import ui, scenes
from atmos_app.widgets import Gtk, GLib
from tests.test_world import triangle

path = scenes.HOME / "Prepared scene.glb"
path.write_bytes(triangle(projection={
    "version": 1, "surfaces": [1, 2, 3],
    "maps": dict.fromkeys(("plate", "sky", "canopy", "mask", "flex", "lamps", "beams"), 0),
    "shift": [0, 0], "skyEdge": 0.4,
}))
app = ui.App()
app.filter_by("Favorites")
app.search.set_text("No matching scene")
with patch.object(app, "choose_file", return_value=path):
    app.import_file()
GLib.timeout_add(650, Gtk.main_quit)
Gtk.main()
assert app.page == "Library" and app.filter == "My scenes" and not app.query
assert app.preview.error is None and app.preview.renderer
assert app.preview.renderer.offset == (0, 0)
key = app.selected
assert scenes.read(key)["layers"][0]["rain"]
app.drop_model(None, None, 0, 0, SimpleNamespace(get_uris=lambda: [path.as_uri()]), 0, None)
assert app.selected == key and len(app.tiles) == 1
app.import_file(scenes.ASSETS / "models/lantern-lake.glb")
assert app.page == "Studio"
"""


UI_TEST = """
from atmos_app import ui, scenes
from atmos_app.widgets import Gtk, GLib, Gdk
ui.load_font()
css=Gtk.CssProvider()
css.load_from_path('assets/style.css')
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
app=ui.App()
def settle():
    GLib.timeout_add(650, Gtk.main_quit)
    Gtk.main()
settle()
assert app.hero.get_allocated_height() > 200
app.select('neon-hour')
app.open('Studio')
settle()
studio=app.studio
studio.toggle(0)
assert not studio.scene['layers'][0]['visible']
studio.restore(studio.undo, studio.redo)
assert studio.scene['layers'][0].get('visible', True)
studio.toggle(0)
studio.save()
assert studio.key not in scenes.STARTERS
assert not scenes.read(studio.key)['layers'][0]['visible']
app.open('Library')
settle()
assert app.hero.get_allocated_height() > 200
assert app.tiles[0].get_allocated_height() > 100
app.filter_by("My scenes")
settle()
assert len(app.tiles) == 1
app.open("Agent tools")
settle()
app.open("Studio")
settle()
assert app.studio.preview.error is None
"""
