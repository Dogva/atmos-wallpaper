"""Per-display atmospheric simulation and GPU lighting for Blender projection rigs."""

import ctypes as c
import os
import random
import subprocess
import tempfile
from functools import lru_cache
from itertools import chain
from pathlib import Path

from .scenes import ROOT
from .world import DEPTH, TEX

# Keep in sync with Layout, Params, flags and weather_field in atmosphere.c.
EFFECTS = (
    "rain",
    "clouds",
    "wind",
    "water",
    "streetlights",
    "lights",
    "fog",
    "exhaust",
    "fireflies",
    "twinkle",
)
FIELDS = (("air", 160, 64, 4), ("waves", 384, 240, 1), ("joints", 96, 1, 4), ("windows", 192, 32, 1))
VOLUME = 0x806F


class Layout(c.Structure):
    _fields_ = [("data", c.c_float * 357), ("count", c.c_int)]


class Params(c.Structure):
    _fields_ = [("flags", c.c_int)] + [
        (key, c.c_float) for key in ("rain", "humidity", "rpm", "lamps", "beams")
    ]


@lru_cache(maxsize=1)
def native():
    if os.name == "nt":
        lib = c.CDLL(str(ROOT / "runtime/bin/atmos-atmosphere.dll"))
    else:
        source = ROOT / "packaging/atmosphere.c"
        output = ROOT / "dist/libatmos-atmosphere.so"
        if not output.exists() or source.stat().st_mtime_ns > output.stat().st_mtime_ns:
            output.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
                build = Path(tmp) / output.name
                subprocess.run(
                    ["cc", "-std=c11", "-O3", "-shared", "-fPIC", source, "-o", build, "-lm"], check=True
                )
                os.replace(build, output)
        lib = c.CDLL(str(output))
    lib.rig_bytes.argtypes = lib.weather_bytes.argtypes = []
    if lib.rig_bytes() != c.sizeof(Layout):
        raise ValueError("Please update the Atmos simulation library.")
    lib.weather_init.argtypes = [c.c_void_p, c.POINTER(Layout), c.c_uint32]
    lib.weather_step.argtypes = [c.c_void_p, c.POINTER(Params), c.c_float]
    lib.weather_init.restype = lib.weather_step.restype = None
    lib.weather_field.argtypes = lib.weather_particles.argtypes = [c.c_void_p, c.c_int]
    lib.weather_field.restype = c.c_void_p
    lib.weather_cells.argtypes = [c.c_void_p]
    lib.weather_cells.restype = None
    return lib


@lru_cache(maxsize=1)
def cells():
    data = c.create_string_buffer(96**3)
    native().weather_cells(data)
    return data


class Simulation:
    """Keep history between frames and across live edits to the same camera rig."""

    def __init__(self, model, seed):
        p = model.projection
        points = p.lamps + p.beams + p.exhaust + p.bounds + p.patches + p.drips
        values = (
            *p.eye,
            *p.right,
            *p.back,
            p.tangent * model.aspect,
            p.tangent * (1 - p.shift[1]),
            *chain.from_iterable(points),
        )
        self.layout = Layout(values, len(p.drips))
        self.seed = seed
        self.lib = native()
        self.state = c.create_string_buffer(self.lib.weather_bytes())
        self.tick = None
        self.suspended = False
        self.offset = 0

    def field(self, i):
        return self.lib.weather_field(self.state, i)

    def advance(self, t, wind, layer):
        flags = sum(1 << i for i, name in enumerate(EFFECTS) if layer[name])
        params = Params(
            flags,
            layer["density"],
            layer["humidity"],
            layer["idle"],
            layer["streetlight_power"],
            layer["headlight_power"],
        )
        target = max(0, int(t * 60 + 1e-5))
        # A fully disabled layer is drawn once at t=0 by the static cache.
        # Preserve the state and exclude its disabled interval from the clock.
        if not flags and self.tick is not None:
            self.suspended = True
            return 0
        if self.suspended:
            self.offset = self.tick + 1 - target
        self.suspended = not flags
        target += self.offset
        if self.tick is None or target < self.tick or target - self.tick > 1800:
            # Warm a fresh, deterministic field for a distant seek. During normal
            # playback all steps are continuous, including at low display rates.
            start = -90 if target <= 1800 else target - 240
            self.lib.weather_init(self.state, self.layout, self.seed + max(0, start))
            self.tick = start
        for i in range(self.tick, target):
            self.lib.weather_step(self.state, params, wind.velocity(max(0, i) / 60))
        self.tick = target
        return flags


def skyline(points, width):
    values = (c.c_float * width)()
    j = 1
    for i in range(width):
        x = (i + 0.5) / width
        while j < len(points) - 1 and x > points[j][0]:
            j += 1
        a, b = points[j - 1], points[j]
        values[i] = a[1] + (b[1] - a[1]) * min(1, max(0, (x - a[0]) / (b[0] - a[0])))
    return values


class Weather:
    def __init__(self, world):
        g, p = world.gl, world.model.projection
        if getattr(world, "simulation", None) is None:
            world.simulation = Simulation(world.model, world.seed)
        width = min(960, max(2, world.width // 2))
        height = min(540, max(2, world.height // 2))
        self.sky = world.target(width, max(2, round(height * 0.48)), False, True)
        self.fog = world.target(width, height, False, True)
        self.maps = {k + "Map": world.textures[i] for k, i in p.maps.items()}
        for name, w, h, channels in FIELDS:
            self.maps[name] = world.texture(
                w, h, 0x8814 if channels == 4 else 0x822E, 0x1908 if channels == 4 else 0x1903, 0x1406
            )
        self.maps["horizon"] = world.texture(2560, 1, 0x822E, 0x1903, 0x1406)
        g.TexSubImage2D(TEX, 0, 0, 0, 2560, 1, 0x1903, 0x1406, skyline(p.horizon, 2560))
        for name, n, data in (
            ("grain", 64, random.Random(world.seed).randbytes(64**3)),
            ("cells", 96, cells()),
        ):
            self.maps[name] = world.new("Textures")
            g.BindTexture(VOLUME, self.maps[name])
            g.TexImage3D(VOLUME, 0, 0x8229, n, n, n, 0, 0x1903, 0x1401, data)
            for param in (0x2800, 0x2801):
                g.TexParameteri(VOLUME, param, 0x2601)
        self.maps.update(skyField=self.sky[1], mistField=self.fog[1])
        self.vao = world.new("VertexArrays")
        self.buffer = world.new("Buffers")
        g.BindVertexArray(self.vao)
        g.BindBuffer(0x8892, self.buffer)
        for i in range(3):
            g.EnableVertexAttribArray(i)
            g.VertexAttribPointer(i, 4, 0x1406, 0, 48, 16 * i)
            g.VertexAttribDivisor(i, 1)
        g.BindVertexArray(0)

    def render(self, world, t, wind):
        g, model, layer, s = world.gl, world.model, world.layer, world.simulation
        p = model.projection
        flags = s.advance(t, wind, layer)
        for i, (name, w, h, channels) in enumerate(FIELDS):
            g.BindTexture(TEX, self.maps[name])
            g.TexSubImage2D(TEX, 0, 0, 0, w, h, 0x1908 if channels == 4 else 0x1903, 0x1406, s.field(i))
        for i, (name, texture) in enumerate(self.maps.items()):
            g.ActiveTexture(0x84C0 + i)
            g.BindTexture(VOLUME if name in ("grain", "cells") else TEX, texture)
        g.ActiveTexture(0x84C0)
        power = (c.c_float * 4).from_address(s.field(4))
        wind_now, _, travel, flow, condensed, _ = (c.c_float * 6).from_address(s.field(6))

        def shader(vert, frag):
            u = g.program(vert, frag)
            for i, name in enumerate(self.maps):
                u(name, i)
            u("vp", *p.vp)
            u("eye", *p.eye)
            u("rightDir", *p.right)
            u("backDir", *p.back)
            u("resolution", float(world.width), float(world.height))
            u("fov", p.tangent * model.aspect, p.tangent)
            u("shift", *p.shift)
            for i, pos in enumerate(p.lamps + p.beams):
                u(f"sourcePos[{i}]", *pos)
                u(f"spot[{i}]", *p.spots[i])
            u(
                "power",
                *(v if layer["streetlights" if i < 2 else "lights"] else 0.0 for i, v in enumerate(power)),
            )
            u("airState", wind_now, travel, flow, condensed)
            u("rainRate", float(layer["density"] if layer["rain"] else 0.0))
            for name in EFFECTS:
                u(name, bool(layer[name]))
            return u

        for target, frag in ((self.sky, "cloudbank.frag"), (self.fog, "mist.frag")):
            world.begin(target)
            shader("screen.vert", frag)
            g.DrawArrays(4, 0, 3)
        world.begin(world.scene)
        g.Enable(DEPTH)
        u = shader("storm.vert", "storm.frag")
        for role, index in enumerate((*p.surfaces, p.tree)):
            u("surface", role)
            u("model", *model.models[index])
            for vao, part in world.meshes[model.nodes[index]["mesh"]]:
                g.BindVertexArray(vao)
                world.draw_mesh(part)
        count = s.lib.weather_particles(s.state, flags)
        if count:
            shader("stormdrop.vert", "stormdrop.frag")
            g.Enable(0x0BE2)
            g.DepthMask(0)
            g.BlendFunc(0x0302, 1)
            g.BindVertexArray(self.vao)
            g.BindBuffer(0x8892, self.buffer)
            g.BufferData(0x8892, count * 48, s.field(5), 0x88E0)
            g.DrawArraysInstanced(4, 0, 6, count)
