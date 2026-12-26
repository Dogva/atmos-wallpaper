"""Test the Windows player's routing and clocks with in-memory desktop windows."""

import json
import queue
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
        left.tick(8, 0, 24, False)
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

    def test_low_impact_reconfigures_paused_output_without_changing_assignment(self):
        self.command("apply", "ember-cape", 1)
        self.command("pause", monitor=1)
        window = self.player.outputs["right"].window
        self.desktop.on_battery.return_value = True
        prefs = {"fps": 60, "auto_pause": True, "low_impact": True}
        with patch.object(win.scenes, "settings", return_value=prefs), patch(
            "atmos_app.player.render_size", return_value=(160, 100)
        ):
            result = self.command("configure")
        self.assertEqual(result["fps"], 10)
        self.assertEqual(result["state"], "paused")
        self.assertEqual(result["id"], "ember-cape")
        self.assertEqual(self.player.outputs["right"].window, window)
        hwnd, width, height, _, dest = self.desktop.present_scaled.call_args.args
        self.assertEqual((hwnd, width, height), (window, 160, 100))
        self.assertEqual(list(dest), [0, 0, 320, 200])

    def test_rate_changes_skip_hidden_frames_and_elapsed_time(self):
        self.command("apply", "last-train", 1)
        output = self.player.outputs["right"]
        output.renderer.desktop_frame = Mock(return_value=output.frame)
        output.present = Mock()
        output.tick(10, 0, 60, False)
        output.tick(10.018, 0.018, 60, False)
        self.assertAlmostEqual(output.next_frame, 10 + 2 / 60)
        output.tick(11, 0.1, 10, False)
        output.tick(11.08, 0.08, 10, False)
        self.assertAlmostEqual(output.next_frame, 11.1)
        before = output.elapsed
        output.tick(11.09, 0.01, 0, True)
        self.assertEqual(output.status()["state"], "hidden")
        self.assertEqual(output.renderer.desktop_frame.call_count, 2)
        self.assertEqual(output.present.call_count, 2)
        output.tick(70, 58.91, 60, False)
        self.assertEqual(output.elapsed, before)
        self.assertAlmostEqual(output.next_frame, 70 + 1 / 60)
        self.assertEqual(output.renderer.desktop_frame.call_count, 3)
        output.tick(71, 1, 60, False)
        self.assertAlmostEqual(output.next_frame, 71 + 1 / 60)

    def test_clock_and_still_reuse_frames(self):
        scene = {"background": {"colors": ["#112233", "#223344"]}, "layers": []}
        with patch.object(win.scenes, "read", return_value=scene):
            self.command("apply", "still", 1)
        output = self.player.outputs["right"]
        output.renderer.desktop_frame = Mock(return_value=output.frame)
        output.tick(10, 0, 60, True)
        output.renderer.desktop_frame.assert_not_called()
        output.motion = "clock"
        with patch.object(win.playback.time, "time", return_value=77.5):
            output.tick(10, 0, 60, False)
        self.assertAlmostEqual(output.next_frame, 52.5)
        output.tick(52, 42, 60, False)
        self.assertEqual(output.renderer.desktop_frame.call_count, 1)

    def test_shell_rebuild_keeps_assignment_and_paused_frame(self):
        self.command("apply", "last-train", 1)
        self.command("pause", monitor=1)
        output = self.player.outputs["right"]
        old = output.window
        output.renderer.desktop_frame = Mock(side_effect=AssertionError("must reuse cached frame"))
        self.desktop.check_desktop.return_value = False
        self.desktop.attach.side_effect = [None, 95]
        output.check_host(10, True)
        self.desktop.check_desktop.assert_called_once()
        checked, rect = self.desktop.check_desktop.call_args.args
        self.assertEqual(checked, old)
        self.assertEqual(bytes(rect), bytes(self.right.rect))
        self.desktop.detach.assert_called_once_with(old)
        self.assertIsNone(output.window)
        self.player.sync()
        self.assertIs(self.player.outputs["right"], output)
        output.check_host(10.5, True)
        self.assertIsNone(output.window)
        output.check_host(12, False)
        self.assertEqual(output.window, 95)
        self.desktop.present.reset_mock()
        output.tick(12, 2, 60, False)
        self.desktop.present.assert_called_once()
        self.assertEqual(output.elapsed, 0)
        self.assertEqual(output.status()["state"], "paused")

    def test_player_waits_for_frames_or_shell_events(self):
        self.command("apply", "last-train", 1)
        self.player.prefs["fps"] = 60
        self.player.mount_repaint = float("inf")
        self.desktop.pump.return_value = 4  # Foreground changed.
        for visibility, sleeping, delay in [
            (win.playback.CLEAR, False, 16_667),
            (win.playback.PARTIAL, False, 100_000),
            (win.playback.COVERED, False, 500_000),
            (win.playback.CLEAR, True, 30_000_000),
        ]:
            self.desktop.desktop_visibility.return_value = visibility
            self.desktop.display_suspended.return_value = sleeping
            self.player.tray_event = Mock(side_effect=[False, True])
            self.desktop.wait_for_work.reset_mock()
            with patch.object(win.time, "monotonic", return_value=100):
                self.player.run(queue.Queue())
            self.desktop.wait_for_work.assert_called_once()
            self.assertAlmostEqual(self.desktop.wait_for_work.call_args.args[0], delay, delta=1)
            self.assertEqual(self.player.outputs["right"].hidden, sleeping or visibility == win.playback.COVERED)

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
