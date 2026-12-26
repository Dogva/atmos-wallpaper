"""Use only a private Xvfb display for integration tests."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from atmos_app import playback, player, scenes


class VisibilityTests(unittest.TestCase):
    def test_per_monitor_limits(self):
        prefs = {"auto_pause": True, "fps": 60}
        left = (-800, 0, 800, 600)
        right = (0, 0, 800, 600)
        editor = ((10, 20, 400, 240), False, True)
        maximized = ((-808, -8, 816, 580), True, False)
        windows = [editor, maximized]
        self.assertEqual(player.desktop_visibility(left, windows), playback.COVERED)
        self.assertEqual(player.desktop_visibility(right, windows), playback.PARTIAL)
        self.assertEqual(player.desktop_visibility(right, [maximized]), playback.CLEAR)
        self.assertEqual(player.desktop_visibility(right, [(right, False, False)]), playback.COVERED)
        self.assertEqual(scenes.frame_limit(prefs, visibility=playback.CLEAR), 60)
        self.assertEqual(scenes.frame_limit(prefs, visibility=playback.PARTIAL), 10)
        self.assertEqual(scenes.frame_limit(prefs, visibility=playback.COVERED), 0)
        prefs["fps"] = 5
        self.assertEqual(scenes.frame_limit(prefs, visibility=playback.PARTIAL), 5)
        prefs["auto_pause"] = False
        self.assertEqual(scenes.frame_limit(prefs, visibility=playback.COVERED), 5)
        self.assertEqual(scenes.frame_limit(prefs, visibility=playback.CLEAR, asleep=True), 0)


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

    def test_low_impact_changes_while_paused(self):
        try:
            status = self.cli("apply", "last-train")
            self.assertEqual(status["fps"], 60)
            self.cli("pause")
            for enabled in (False, True):
                (Path(self.env["ATMOS_HOME"]) / "settings.json").write_text(
                    json.dumps({"fps": 45, "low_impact": enabled})
                )
                subprocess.run(
                    [sys.executable, "-c", "from atmos_app import player; player.control('configure')"],
                    cwd=scenes.ROOT, env=self.env, check=True, timeout=10,
                )
                result = self.cli("status")
                self.assertEqual(result["state"], "paused")
                limit = 10 if result["on_battery"] else 15
                self.assertEqual(result["fps"], limit if enabled else 45)
        finally:
            self.cli("stop")

    def test_playback(self):
        try:
            self.assertEqual(self.cli("apply", "last-train")["state"], "playing")
            self.assertEqual(self.cli("pause")["state"], "paused")
            self.assertEqual(self.cli("resume")["state"], "playing")
            still = self.cli("toggle", "ember-cape", "landscape", "off")["id"]
            self.assertEqual(self.cli("apply", still)["motion"], "still")
            self.assertEqual(self.cli("status")["id"], still)
        finally:
            self.assertEqual(self.cli("stop")["state"], "stopped")

    @unittest.skipUnless(shutil.which("xprop"), "install x11-utils to inspect window hints")
    def test_wallpaper_uses_desktop_layer_without_below_hint(self):
        try:
            self.cli("apply", "ember-cape")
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

    def test_preview_suspends_when_unfocused(self):
        subprocess.run(
            [sys.executable, "-c", FOCUS_TEST], cwd=scenes.ROOT, env=self.env, timeout=10, check=True
        )

    def test_wallpaper_import(self):
        subprocess.run(
            [sys.executable, "-c", IMPORT_TEST], cwd=scenes.ROOT, env=self.env, timeout=15, check=True
        )


FOCUS_TEST = """
from atmos_app.widgets import Gdk, Gtk, GLib, Preview

def settle():
    GLib.timeout_add(150, Gtk.main_quit)
    Gtk.main()

app, other = Gtk.Window(), Gtk.Window()
preview = Preview({"background": {"colors": ["#112233", "#223344"]}, "layers": [{"type": "rain"}]})
app.set_default_size(320, 180)
app.add(preview)
app.show_all()
other.show()
app.get_window().focus(Gdk.CURRENT_TIME)
settle()
assert preview.clock.tick and not preview.clock.timeout
other.get_window().focus(Gdk.CURRENT_TIME)
settle()
assert not preview.clock.tick and not preview.clock.timeout
elapsed = preview.clock.elapsed()
settle()
assert preview.clock.elapsed() == elapsed
app.get_window().focus(Gdk.CURRENT_TIME)
settle()
assert preview.clock.tick and preview.clock.elapsed() > elapsed
preview.toggle()
other.get_window().focus(Gdk.CURRENT_TIME)
settle()
app.get_window().focus(Gdk.CURRENT_TIME)
settle()
assert preview.paused and not preview.clock.tick
preview.fps = 10
preview.toggle()
assert preview.clock.timeout and not preview.clock.tick
app.hide()
assert not preview.clock.timeout
app.destroy()
other.destroy()
"""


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
app.import_file(scenes.ROOT / "tests/fixtures/lantern-lake.glb")
assert app.page == "Studio"
"""


UI_TEST = """
from atmos_app import ui, scenes
from atmos_app.widgets import Gtk, GLib, Gdk
ui.load_font()
css=Gtk.CssProvider()
css.load_from_path('assets/style.css')
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
scenes.write_json(scenes.HOME / "settings.json", {"selected": "lantern-lake"})
app=ui.App()
def settle():
    GLib.timeout_add(650, Gtk.main_quit)
    Gtk.main()
settle()
assert app.hero.get_allocated_height() > 200
assert app.selected == 'last-train' and len(app.tiles) == 3
# Give the gallery enough custom scenes to scroll.
extras = [
    scenes.save({"name": str(i), "background": {"colors": ["#133955", "#ffffff"]}, "layers": []})
    for i in range(10)
]
app.refresh_library()
settle()
# Selecting a thumbnail should keep the gallery in place and retain its cached art.
scroll = app.library_scroll.get_vadjustment()
scroll.set_value(scroll.get_upper())
settle()
thumb = app.cards['ember-cape'][0].get_parent()
cached = thumb.get_child().renderer
control = thumb.get_parent()
assert control.get_can_focus()
control.grab_focus()
position = scroll.get_value()
assert position > 0
control.clicked()
settle()
assert app.selected == 'ember-cape' and app.get_focus() == control
assert cached is not None and thumb.get_child().renderer is cached
assert scroll.get_value() == position
# GTK rounds the fitted frame to whole pixels (e.g. 819 × 461).
w, h = app.preview.size
assert abs(w - h * app.items[app.selected]["aspect"]) <= 1
assert app.preview.renderer.offset == (0, 0)
assert all(not tile.get_child().clock.tick and not tile.get_child().clock.timeout for tile in app.tiles)
app.hero_tools.get_children()[0].clicked()
assert app.preview.paused and not app.preview.clock.tick and not app.preview.clock.timeout
app.favorite(app.selected)
assert app.preview.paused and not app.preview.clock.tick and not app.preview.clock.timeout
# A workspace change must also dispose open popovers outside the content tree.
anchor = app.hero_tools.get_children()[0]
menu = ui.popover(anchor)
closed = []
menu.connect("destroy", lambda *_: closed.append(True))
menu.show_all()
menu.popup()
app.select('last-train')
assert closed
app.open('Studio')
settle()
studio=app.studio
assert studio.layer_scroll.get_allocated_height() < studio.field_scroll.get_allocated_height()
seed = next(w for w in studio.weather.get_children()[-1].get_children() if isinstance(w, Gtk.SpinButton))
seed.set_value(39021)
assert studio.scene["weather"]["seed"] == 39021
studio.restore(studio.undo, studio.redo)
assert studio.scene == studio.initial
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
assert len(app.tiles) == len(extras) + 1
app.open("Agent tools")
settle()
app.open("Studio")
settle()
assert app.studio.preview.error is None
"""
