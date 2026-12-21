"""Atmos program example. Koi seek successive targets and leave fading ripples."""

import math
import random

# Supplied by Atmos at startup.
# ruff: noqa: F821
W: int
H: int
rng: random.Random

fish = []
ripples = []
for i in range(12):
    fish.append(
        {
            "x": rng.random(),
            "y": rng.random(),
            "angle": rng.random() * math.tau,
            "size": rng.uniform(0.04, 0.085),
            "speed": rng.uniform(0.02, 0.06),
            "phase": rng.random() * math.tau,
            "next_turn": 0,
            "pattern": i % 3,
        }
    )


def update(dt, wind):
    for f in fish:
        f["next_turn"] -= dt
        if f["next_turn"] < 0:
            f["tx"], f["ty"] = rng.uniform(0.05, 0.95), rng.uniform(0.05, 0.95)
            f["next_turn"] = rng.uniform(3, 14)
        heading = math.atan2((f["ty"] - f["y"]) * H, (f["tx"] - f["x"]) * W)
        turn = (heading - f["angle"] + math.pi) % math.tau - math.pi
        f["angle"] += min(1.1, max(-1.1, turn * 2)) * dt
        f["phase"] += dt * (4 + abs(turn))
        f["x"] += dt * math.cos(f["angle"]) * f["speed"] * H / W
        f["y"] += dt * math.sin(f["angle"]) * f["speed"]
        if rng.random() < 0.16 * dt:
            ripples.append([f["x"], f["y"], 0])
    for r in ripples:
        r[0] += wind * 0.004 * dt
        r[2] += dt
    ripples[:] = [r for r in ripples if r[2] < 3]


def draw(c):
    for f in fish:
        c.save()
        c.translate(f["x"] * W, f["y"] * H)
        c.rotate(f["angle"])
        c.scale(f["size"] * H, f["size"] * H)
        for side in (-1, 1):
            c.set_source_rgba(1, 0.85, 0.61, 0.65)
            c.move_to(0.1, 0)
            c.curve_to(0, side * 0.35, -0.35, side * 0.42, -0.19, side * 0.24)
            c.fill()
        c.save()
        c.translate(-0.48, 0)
        c.rotate(0.45 * math.sin(f["phase"]))
        c.move_to(0, 0)
        c.line_to(-0.36, 0.18)
        c.line_to(-0.26, 0)
        c.line_to(-0.36, -0.18)
        c.fill()
        c.restore()
        c.set_source_rgb(1, 0.9, 0.75) if f["pattern"] else c.set_source_rgb(1, 0.4, 0.07)
        c.move_to(-0.58, 0)
        c.curve_to(0.3, -0.39, 0.47, -0.12, 0.47, 0)
        c.curve_to(0.47, 0.12, 0.3, 0.39, -0.58, 0)
        c.fill_preserve()
        c.clip()
        for x, y, radius in [(0.26, 0.06, 0.14), (0.03, -0.13, 0.15), (-0.27, 0, 0.07)]:
            c.set_source_rgb(0.98, 0.23, 0.02)
            c.arc(x, y, radius, 0, math.tau)
            c.fill()
        c.set_source_rgb(0.03, 0.07, 0.1)
        for side in (-1, 1):
            c.arc(0.35, side * 0.11, 0.027, 0, math.tau)
            c.fill()
        c.restore()
    for x, y, age in ripples:
        c.set_line_width(H / 900)
        c.set_source_rgba(0.5, 0.9, 1, (1 - age / 3) * 0.47)
        c.arc(x * W, y * H, age * H * 0.04, 0, math.tau)
        c.stroke()
