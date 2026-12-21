"""Layered photo weather, using synthetic geometry and no personal artwork."""

import ctypes as c
import unittest
from types import SimpleNamespace

from atmos_app import scenes
from atmos_app.atmosphere import EFFECTS
from atmos_app.bluehour import KEY, Simulation
from atmos_app.weather import Wind


def simulation(seed=123):
    rig = SimpleNamespace(
        eye=(0, 1.5, 9),
        right=(1, 0, 0),
        back=(0, 0, 1),
        tangent=0.45,
        shift=(0, -0.1),
        lamps=[(-1, 6, -6), (1, 6, -6)],
        beams=[(-1, 0.7, 1), (1, 0.7, 1)],
        exhaust=[(-2, 0.3, 0), (-1, 0.1, 0)],
        bounds=[(-2, 0.2, -1), (2, 0.7, 1), (-1, 0.7, -0.7), (1, 1.4, 0.7)],
        patches=[(-2, 1, -1), (2, 1, -1), (2, 1, 1), (-2, 1, 1)] * 5,
        drips=[(0, 2, 1, 0.5)],
    )
    return Simulation(SimpleNamespace(projection=rig, aspect=16 / 9), seed)


def state(sim):
    return [c.string_at(sim.field(i), n) for i, n in ((0, 65536), (1, 1536), (2, 24576), (3, 71680))]


def particles(sim, flags):
    return c.string_at(sim.field(4), sim.lib.bh_particles(sim.state, flags) * 48)


def power(sim):
    return tuple((c.c_float * 4).from_address(sim.field(7)))


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.wind = Wind({"weather": {"seed": 123, "wind": 0.3, "gusts": 0.6}})
        self.layer = scenes.expanded({"type": "world", "rain": True, "fireflies": True})

    def test_frame_rate_does_not_change_the_weather(self):
        a, b = simulation(), simulation()
        flags = a.advance(3, self.wind, self.layer)
        for t in (0, 0.4, 0.4, 0.918, 1.5, 2.2, 3):
            b.advance(t, self.wind, self.layer)
        self.assertEqual(particles(a, flags), particles(b, flags))
        self.assertEqual(state(a), state(b))
        self.assertEqual(a.keys, b.keys)
        other = simulation(7)
        other.advance(3, self.wind, self.layer)
        self.assertNotEqual(state(a), state(other))

    def test_cloud_keys_surround_the_current_time(self):
        sim = simulation()
        for t in (0, 1.99, 2, 2.01, 7.5, 5000, 5003, 1):
            sim.advance(t, self.wind, self.layer)
            index = int(t * 60 + 1e-5) // KEY
            self.assertEqual([k.index for k in sim.keys], [index - 2, index - 1, index])

    def test_wind_history_and_suspended_clock(self):
        a, b = simulation(), simulation()
        a.advance(1, self.wind, self.layer)
        b.advance(1, Wind({"weather": {"wind": -0.9, "gusts": 0}}), self.layer)
        for sim in (a, b):
            sim.advance(1.1, self.wind, self.layer)
        self.assertNotEqual(state(a)[1], state(b)[1])
        off = {**self.layer, **dict.fromkeys(EFFECTS, False)}
        tick = a.tick
        self.assertEqual(a.advance(0, self.wind, off), 0)
        self.assertEqual(a.tick, tick)
        a.advance(60, self.wind, self.layer)
        self.assertEqual(a.tick, tick + 1)

    def test_rain_stops_and_ripples_decay(self):
        sim = simulation()
        flags = sim.advance(2, self.wind, self.layer)
        self.assertGreater(sim.lib.bh_rings(sim.state), 100)
        raining = len(particles(sim, flags))
        self.layer.update(rain=False, exhaust=False, fireflies=False)
        flags = sim.advance(2.1, self.wind, self.layer)
        self.assertGreater(sim.lib.bh_rings(sim.state), 0)
        self.assertLess(len(particles(sim, flags)), raining / 2)
        flags = sim.advance(12, self.wind, self.layer)
        self.assertEqual(sim.lib.bh_rings(sim.state), 0)
        self.assertFalse(particles(sim, flags))

    def test_lights_follow_their_switches(self):
        a, b = simulation(), simulation()
        self.layer.update(lights=False)
        a.advance(4, self.wind, self.layer)
        self.layer.update(lights=True, streetlights=False)
        b.advance(4, self.wind, self.layer)
        self.assertNotEqual(power(a), power(b))
        self.assertTrue(power(a)[0] > 0 and power(a)[2] == 0)
        self.assertTrue(power(b)[0] == 0 and power(b)[2] > 0)


if __name__ == "__main__":
    unittest.main()
