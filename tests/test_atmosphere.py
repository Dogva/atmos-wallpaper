"""History, impact, and playback tests using synthetic geometry and no personal artwork."""

import ctypes as c
import unittest
from types import SimpleNamespace

from atmos_app import scenes
from atmos_app.atmosphere import EFFECTS, Simulation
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


def impacts(sim):
    return tuple((c.c_uint32 * 2).from_address(sim.field(7)))


def particles(sim, flags):
    count = sim.lib.weather_particles(sim.state, flags)
    return c.string_at(sim.field(5), count * 48)


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.wind = Wind({"weather": {"seed": 123, "wind": 0.3, "gusts": 0.6}})
        self.layer = scenes.expanded({"type": "world", "rain": True, "fireflies": True})

    def test_fixed_step_matches_irregular_frame_times(self):
        a, b = simulation(), simulation()
        flags = a.advance(2, self.wind, self.layer)
        for t in (0, 0.4, 0.4, 0.918, 1.5, 2):
            b.advance(t, self.wind, self.layer)
        self.assertEqual(particles(a, flags), particles(b, flags))
        self.assertEqual(c.string_at(a.field(0), 160 * 64 * 16), c.string_at(b.field(0), 160 * 64 * 16))
        self.assertEqual(impacts(a), impacts(b))
        self.assertTrue(all(impacts(a)))
        self.assertNotEqual(a.field(0), b.field(0))

    def test_history_survives_wind_change_and_last_switch(self):
        a, b = simulation(), simulation()
        a.advance(1, self.wind, self.layer)
        b.advance(1, Wind({"weather": {"wind": -0.9, "gusts": 0}}), self.layer)
        for sim in (a, b):
            flags = sim.advance(1.1, self.wind, self.layer)
        self.assertNotEqual(c.string_at(a.field(2), 96 * 16), c.string_at(b.field(2), 96 * 16))
        self.assertNotEqual(particles(a, flags), particles(b, flags))
        self.assertNotEqual(c.string_at(a.field(0), 160 * 64 * 16), c.string_at(b.field(0), 160 * 64 * 16))
        off = {**self.layer, **dict.fromkeys(EFFECTS, False)}
        tick = a.tick
        self.assertEqual(a.advance(0, self.wind, off), 0)
        self.assertEqual(a.tick, tick)
        a.advance(60, self.wind, self.layer)
        self.assertEqual(a.tick, tick + 1)

    def test_rain_stops_and_ripples_decay(self):
        sim = simulation()
        sim.advance(1, self.wind, self.layer)
        before = impacts(sim)
        self.layer.update(rain=False, exhaust=False, fireflies=False)
        flags = sim.advance(1.01667, self.wind, self.layer)
        # All remaining particles are rings from real impacts.
        rings = particles(sim, flags)
        self.assertTrue(rings)
        self.assertEqual(
            {c.c_float.from_buffer_copy(rings, i + 32).value for i in range(0, len(rings), 48)}, {5}
        )
        sim.advance(2.2, self.wind, self.layer)
        self.assertFalse(particles(sim, flags))
        self.assertEqual(impacts(sim), before)

    def test_lights_and_clouds_respond_to_controls(self):
        a, b = simulation(), simulation()
        self.layer.update(rain=False, humidity=0, lights=False)
        a.advance(4, self.wind, self.layer)
        self.layer.update(humidity=1, lights=True, streetlights=False)
        b.advance(4, self.wind, self.layer)
        pa = (c.c_float * 4).from_address(a.field(4))
        pb = (c.c_float * 4).from_address(b.field(4))
        self.assertTrue(pa[0] > 0 and pa[2] == 0)
        self.assertTrue(pb[0] == 0 and pb[2] > 0)
        self.assertLess(
            (c.c_float * 6).from_address(a.field(6))[4], (c.c_float * 6).from_address(b.field(6))[4]
        )
