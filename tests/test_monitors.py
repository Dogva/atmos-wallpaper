"""Test the Windows player's routing and clocks with in-memory desktop windows."""

import json
import unittest
from unittest.mock import Mock, patch

from atmos_app import windows_player as win


def display(number, device, x):
    return win.Display(win.RECT(x, 0, x + 320, 200), number, int(x == 0), device)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.left = display(2, "left", -320)
        self.right = display(1, "right", 0)
        self.layout = [self.right, self.left]
        self.desktop = Mock()
        self.desktop.attach.side_effect = range(1, 100)
        self.desktop.alive.return_value = True
        self.enterContext(patch.object(win, "native", return_value=self.desktop))
        self.enterContext(patch.object(win, "displays", side_effect=lambda: self.layout))
        self.enterContext(
            patch.object(win.scenes, "settings", return_value={"fps": 24, "auto_pause": True})
        )
        self.player = win.Player()

    def command(self, action, key=None, monitor=None):
        return self.player.request(json.dumps([action, key, monitor]))

    def test_independent_playback(self):
        first = self.command("apply", "ember-cape", 2)
        self.assertEqual([m["id"] for m in first["monitors"]], [None, "ember-cape"])
        left = self.player.outputs["left"]
        left.tick(10, 2, 24, False)
        self.command("pause", monitor=2)
        both = self.command("apply", "last-train", 1)
        self.assertIsNone(both["id"])
        self.assertIs(left, self.player.outputs["left"])
        left.tick(11, 1, 24, False)
        self.assertEqual(left.elapsed, 2)
        self.assertEqual(both["monitors"][1]["state"], "paused")
        with self.assertRaises(ValueError):
            self.command("apply", "ember-cape", 7)
        self.assertEqual(self.player.status(), both)
        self.command("stop", monitor=1)
        self.player.sync()
        self.assertEqual(list(self.player.outputs), ["left"])
        self.command("resume", monitor=2)
        left.tick(12, 1, 24, False)
        self.assertEqual(left.elapsed, 3)
        self.assertEqual(self.command("stop")["state"], "stopped")

    def test_edits_and_deletes_only_target_matching_displays(self):
        self.command("apply", "ember-cape")
        self.command("apply", "far-side", 1)
        right = self.player.outputs["right"]
        self.command("pause", monitor=2)
        changed = self.command("refresh", ["ember-cape", "last-train"])
        self.assertEqual([m["id"] for m in changed["monitors"]], ["far-side", "last-train"])
        self.assertEqual(changed["monitors"][1]["state"], "paused")
        self.assertIs(right, self.player.outputs["right"])
        self.command("remove", ["last-train", None])
        self.assertEqual(self.player.outputs, {"right": right})
        all_displays = self.command("apply", "ember-cape")
        self.assertEqual([m["id"] for m in all_displays["monitors"]], ["ember-cape"] * 2)

    def test_reconnect_and_renumber(self):
        self.command("apply", "ember-cape", 1)
        self.command("apply", "far-side", 2)
        self.layout = [self.right]
        self.player.sync()
        self.assertNotIn("left", self.player.outputs)
        self.layout = [display(1, "left", 0), display(2, "right", 320)]
        self.player.sync()
        self.assertEqual([m["id"] for m in self.player.status()["monitors"]], ["far-side", "ember-cape"])
        self.command("stop", monitor=1)
        self.assertEqual(list(self.player.outputs), ["right"])

    def test_failure_keeps_previous_assignment(self):
        self.command("apply", "ember-cape", 2)
        self.desktop.attach.side_effect = [None]
        with self.assertRaises(ValueError):
            self.command("apply", "far-side")
        self.assertEqual(self.player.status()["id"], "ember-cape")
        self.assertEqual(list(self.player.outputs), ["left"])
