"""Blue Hour renderer: a photographic Blender projection relit by live weather.

packaging/bluehour.c owns all motion. The shaders in shaders/bluehour own the light.
Cloud keys are marched a few rows per frame, then warped along the wind, which gives
a volumetric sky for roughly the price of a texture lookup.
"""

import ctypes as c
import os
import subprocess
import tempfile
from collections import deque
from functools import lru_cache
from itertools import chain
from typing import NamedTuple

from .atmosphere import EFFECTS, Layout, Params
from .scenes import ROOT
from .world import DEPTH, TEX

VOLUME = 0x806F
BLEND, SCISSOR = 0x0BE2, 0x0C11
KEY = 120  # simulation ticks between two cloud keys
SKY = (-0.04, -0.05, 1.08, 0.61)  # image window of a key, with room to drift
FIELDS = (  # name, native field, width, height, channels
    ("joints", 1, 96, 1, 4),
    ("windows", 2, 192, 32, 1),
    ("plume", 3, 176, 104, 1),
)


@lru_cache(maxsize=1)
def native():
    if os.name == "nt":
        lib = c.CDLL(str(ROOT / "runtime/bin/atmos-bluehour.dll"))
    else:
        source = ROOT / "packaging/bluehour.c"
        output = ROOT / "dist/libatmos-bluehour.so"
        if not output.exists() or source.stat().st_mtime_ns > output.stat().st_mtime_ns:
            output.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
                build = os.path.join(tmp, output.name)
                subprocess.run(
                    ["cc", "-std=c11", "-O3", "-shared", "-fPIC", source, "-o", build, "-lm"], check=True
                )
                os.replace(build, output)
        lib = c.CDLL(str(output))
    lib.bh_bytes.argtypes = lib.bh_layout.argtypes = []
    if lib.bh_layout() != c.sizeof(Layout):
        raise ValueError("Please update the Atmos simulation library.")
    lib.bh_init.argtypes = [c.c_void_p, c.POINTER(Layout), c.c_uint32, c.c_int]
    lib.bh_step.argtypes = [c.c_void_p, c.POINTER(Params), c.c_float]
    lib.bh_noise.argtypes = [c.c_void_p]
    lib.bh_init.restype = lib.bh_step.restype = lib.bh_noise.restype = None
    lib.bh_field.argtypes = lib.bh_particles.argtypes = [c.c_void_p, c.c_int]
    lib.bh_field.restype = c.c_void_p
    lib.bh_rings.argtypes = [c.c_void_p]
    return lib


@lru_cache(maxsize=1)
def noise():
    data = c.create_string_buffer(4 * 128**3)
    native().bh_noise(data)
    return data


class Key(NamedTuple):
    """The air mass at one instant. Cloud textures are drawn from these."""

    index: int
    cover: bytes
    drift: tuple
    evolve: float


class Simulation:
    """Fixed-step state for one display. It outlives renderers across live edits."""

    def __init__(self, model, seed):
        p = model.projection
        points = p.lamps + p.beams + p.exhaust + p.bounds + p.patches + p.drips
        self.layout = Layout(
            (
                *p.eye,
                *p.right,
                *p.back,
                p.tangent * model.aspect,
                p.tangent * (1 - p.shift[1]),
                *chain.from_iterable(points),
            ),
            len(p.drips),
        )
        self.seed = seed
        self.lib = native()
        self.state = c.create_string_buffer(self.lib.bh_bytes())
        self.keys = deque(maxlen=3)
        self.tick = None
        self.suspended = False
        self.offset = 0

    def field(self, i):
        return self.lib.bh_field(self.state, i)

    def air(self):
        return (c.c_double * 5).from_address(self.field(6))

    def advance(self, t, wind, layer):
        flags = sum(1 << i for i, name in enumerate(EFFECTS) if layer[name])
        target = max(0, int(t * 60 + 1e-5))
        # With every effect off the frame is cached at t=0. Keep the weather and
        # leave the disabled interval out of its clock.
        if not flags and self.tick is not None:
            self.suspended = True
            return 0
        if self.suspended:
            self.offset = self.tick + 1 - target
        self.suspended = not flags
        target += self.offset
        if self.tick is None or target < self.tick or target - self.tick > 1800:
            start = -3 * KEY if target <= 1800 else target - 3 * KEY
            self.lib.bh_init(self.state, self.layout, self.seed, start)
            self.keys.clear()
            self.tick = start
        params = Params(
            flags,
            layer["density"],
            layer["humidity"],
            layer["idle"],
            layer["streetlight_power"],
            layer["headlight_power"],
        )
        for i in range(self.tick, target):
            if i % KEY == 0:
                self.snapshot(i // KEY)
            self.lib.bh_step(self.state, params, wind.velocity(max(0, i) / 60))
        self.tick = target
        if target % KEY == 0 and (not self.keys or self.keys[-1].index != target // KEY):
            self.snapshot(target // KEY)
        return flags

    def snapshot(self, index):
        if self.keys and self.keys[-1].index == index:
            return
        x, z, evolve, *_ = self.air()
        self.keys.append(Key(index, c.string_at(self.field(0), 128 * 128 * 4), (x, z), evolve))


class Weather:
    def __init__(self, world):
        g, p = world.gl, world.model.projection
        if not isinstance(getattr(world, "simulation", None), Simulation):
            world.simulation = Simulation(world.model, world.seed)
        w, h = world.width, world.height
        detail = min(1.0, w / 2560)
        key_w = max(64, round(1660 * max(0.4, detail)))
        key_h = max(32, round(key_w * SKY[3] / SKY[2] / world.model.aspect))
        self.slots = [world.target(key_w, key_h, False, True) for _ in range(3)]
        for _, color, _, _ in self.slots:
            g.BindTexture(TEX, color)
            g.GenerateMipmap(TEX)
            g.TexParameteri(TEX, 0x2801, 0x2703)
        self.drawn = [None] * 3  # (key, rows finished, humidity, clouds)
        self.ripples = world.target(max(2, w * 3 // 4), max(2, h * 3 // 4), False, True)
        self.mist = world.target(max(2, min(960, w // 2)), max(2, min(540, h // 2)), False, True)
        self.pyramid = []
        bw, bh = w // 2, h // 2
        # The Cycles passes already contain the optical glow of the original shot.
        while not p.baked and min(bw, bh) >= 8 and len(self.pyramid) < 7:
            self.pyramid.append(
                (world.target(bw, bh, False, True), world.target(bw, bh, False, True))
            )
            bw, bh = bw // 2, bh // 2
        self.maps = {k + "Map": world.textures[i] for k, i in p.maps.items()}
        for name, _, fw, fh, n in FIELDS:
            self.maps[name] = world.texture(
                fw, fh, 0x8814 if n == 4 else 0x822E, 0x1908 if n == 4 else 0x1903, 0x1406
            )
        self.cover = world.texture(128, 128, 0x822E, 0x1903, 0x1406)
        for axis in (0x2802, 0x2803):
            g.TexParameteri(TEX, axis, 0x2901)
        g.TexParameteri(TEX, 0x2801, 0x2601)
        self.noise = world.new("Textures")
        g.BindTexture(VOLUME, self.noise)
        g.TexImage3D(VOLUME, 0, 0x8058, 128, 128, 128, 0, 0x1908, 0x1401, noise())
        g.GenerateMipmap(VOLUME)
        g.TexParameteri(VOLUME, 0x2801, 0x2703)
        g.TexParameteri(VOLUME, 0x2800, 0x2601)
        self.maps.update(ripples=self.ripples[1], mist=self.mist[1])
        self.quads = [self.instances(world, 3), self.instances(world, 2)]

    @staticmethod
    def instances(world, slots):
        g = world.gl
        vao, buffer = world.new("VertexArrays"), world.new("Buffers")
        g.BindVertexArray(vao)
        g.BindBuffer(0x8892, buffer)
        for i in range(slots):
            g.EnableVertexAttribArray(i)
            g.VertexAttribPointer(i, 4, 0x1406, 0, 16 * slots, 16 * i)
            g.VertexAttribDivisor(i, 1)
        g.BindVertexArray(0)
        return vao, buffer, 16 * slots

    def draw_instances(self, g, quads, data, count):
        vao, buffer, size = quads
        g.BindVertexArray(vao)
        g.BindBuffer(0x8892, buffer)
        g.BufferData(0x8892, count * size, data, 0x88E0)
        g.DrawArraysInstanced(4, 0, 6, count)

    def march(self, world, shader, slot, key, share):
        """Bring one cloud key up to the requested share of finished rows."""
        g, layer = world.gl, world.layer
        fbo, color, w, h = self.slots[slot]
        stamp = key, layer["humidity"], layer["clouds"]
        done = self.drawn[slot][1] if self.drawn[slot] and self.drawn[slot][0] == stamp else 0
        rows = min(h, -int(-h * share // 1))
        if rows <= done:
            return
        g.BindFramebuffer(0x8D40, fbo)
        g.Viewport(0, 0, w, h)
        g.Disable(DEPTH)
        g.Disable(BLEND)
        g.Enable(SCISSOR)
        g.Scissor(0, done, w, rows - done)
        u = shader("screen.vert", "bluehour/sky.frag")
        g.ActiveTexture(0x84C0)
        g.BindTexture(TEX, self.cover)
        g.TexSubImage2D(TEX, 0, 0, 0, 128, 128, 0x1903, 0x1406, key.cover)
        u("cover", 0)
        u("drift", key.drift[0], 0.0, key.drift[1])
        u("evolve", float(key.evolve))
        u("humidity", float(layer["humidity"]))
        g.BindVertexArray(world.empty)
        g.DrawArrays(4, 0, 3)
        g.Disable(SCISSOR)
        self.drawn[slot] = stamp, rows
        if rows == h:
            g.BindTexture(TEX, color)
            g.GenerateMipmap(TEX)

    def render(self, world, t, wind):
        g, model, layer, s = world.gl, world.model, world.layer, world.simulation
        p = model.projection
        flags = s.advance(t, wind, layer)
        power = (c.c_float * 4).from_address(s.field(7))
        speed, gust, squall, *_ = (c.c_float * 6).from_address(s.field(9))
        air = s.air()
        a, b, pending = s.keys
        phase = min(1.0, max(0.0, s.tick / KEY - pending.index))
        now = [x + (y - x) * phase for x, y in zip(a.drift, b.drift)]
        textures = {
            "keyA": self.slots[a.index % 3][1],
            "keyB": self.slots[b.index % 3][1],
            **self.maps,
        }

        def shader(vert, frag):
            u = g.program(vert, frag)
            u("noise", 15)
            u("baked", p.baked)
            u("cloudAtmos", *now)
            u("humidity", float(layer["humidity"]))
            for i, name in enumerate(textures):
                u(name, i)
            u("vp", *p.vp)
            u("eye", *p.eye)
            u("rightDir", *p.right)
            u("backDir", *p.back)
            u("lens", p.tangent * model.aspect, p.tangent)
            u("horizon", (1 - p.shift[1]) / 2)
            u("resolution", float(world.width), float(world.height))
            for i, pos in enumerate(p.lamps + p.beams):
                u(f"sourcePos[{i}]", *pos)
                u(f"spot[{i}]", *p.spots[i])
            u("power", *(v if layer["streetlights" if i < 2 else "lights"] else 0.0 for i, v in enumerate(power)))
            u("frame", *SKY)
            u("sinceA", now[0] - a.drift[0], 0.0, now[1] - a.drift[1])
            u("sinceB", now[0] - b.drift[0], 0.0, now[1] - b.drift[1])
            u("keyMix", phase)
            u("airState", speed, gust, squall, air[4] % 1000.0)
            u("travel", air[3])
            u("outlet", *p.exhaust[0])
            u("rainRate", max(0.0, layer["density"] * (1 + 0.42 * squall)) if layer["rain"] else 0.0)
            for name in EFFECTS:
                u(name, bool(layer[name]))
            return u

        g.ActiveTexture(0x84C0 + 15)
        g.BindTexture(VOLUME, self.noise)
        for key, share in ((a, 1.0), (b, 1.0), (pending, phase)):
            self.march(world, shader, key.index % 3, key, share)

        for i, (name, field, w, h, n) in enumerate(FIELDS):
            g.BindTexture(TEX, self.maps[name])
            g.TexSubImage2D(TEX, 0, 0, 0, w, h, 0x1908 if n == 4 else 0x1903, 0x1406, s.field(field))

        world.begin(self.ripples)
        count = s.lib.bh_rings(s.state) if layer["water"] else 0
        if count:
            shader("bluehour/ripple.vert", "bluehour/ripple.frag")
            g.Enable(BLEND)
            g.BlendFunc(1, 1)
            self.draw_instances(g, self.quads[1], s.field(5), count)

        for i, texture in enumerate(textures.values()):
            g.ActiveTexture(0x84C0 + i)
            # A target must not be bound while it is being drawn.
            g.BindTexture(TEX, 0 if texture == self.mist[1] else texture)
        world.begin(self.mist)
        shader("screen.vert", "bluehour/mist.frag")
        g.DrawArrays(4, 0, 3)
        g.ActiveTexture(0x84C0 + list(textures).index("mist"))
        g.BindTexture(TEX, self.mist[1])

        world.begin(world.scene)
        g.Enable(DEPTH)
        u = shader("bluehour/scene.vert", "bluehour/cycles.frag" if p.baked else "bluehour/scene.frag")
        for role, index in enumerate(p.surfaces):
            u("surface", role)
            u("model", *model.models[index])
            for vao, part in world.meshes[model.nodes[index]["mesh"]]:
                g.BindVertexArray(vao)
                world.draw_mesh(part)
        count = s.lib.bh_particles(s.state, flags)
        if count:
            shader("bluehour/drop.vert", "bluehour/drop.frag")
            g.Enable(BLEND)
            g.DepthMask(0)
            g.BlendFunc(1, 1)
            self.draw_instances(g, self.quads[0], s.field(4), count)
            g.DepthMask(1)
        g.ActiveTexture(0x84C0)

    def finish(self, world):
        """Spread the bright lamps through a half-resolution pyramid, then grade."""
        g = world.gl
        g.ActiveTexture(0x84C0)
        if world.model.projection.baked:
            world.begin(world.final)
            u = g.program("screen.vert", "final.frag")
            g.BindTexture(TEX, world.scene[1])
            u("scene", 0)
            u("projected", True)
            g.DrawArrays(4, 0, 3)
            return

        def blur(target, source, stage, blend=False):
            g.BindFramebuffer(0x8D40, target[0])
            g.Viewport(0, 0, target[2], target[3])
            g.Disable(DEPTH)
            (g.Enable if blend else g.Disable)(BLEND)
            u = g.program("screen.vert", "bluehour/bloom.frag")
            g.BindTexture(TEX, source[1])
            u("source", 0)
            u("stage", stage)
            u("texel", *(0.5 / n if stage < 2 else 1.0 / n for n in source[2:]))
            g.DrawArrays(4, 0, 3)

        g.BindVertexArray(world.empty)
        source = world.scene
        for i, (down, _) in enumerate(self.pyramid):
            blur(down, source, 0 if i == 0 else 1)
            source = down
        g.BlendFunc(1, 1)
        for i in range(len(self.pyramid) - 2, -1, -1):
            # Each level keeps its own light and receives the wider glow below it.
            down, up = self.pyramid[i]
            blur(up, down, 2)
            blur(up, self.pyramid[i + 1][1 if i + 2 < len(self.pyramid) else 0], 2, True)
        world.begin(world.final)
        u = g.program("screen.vert", "bluehour/finish.frag")
        u("scene", 0)
        u("glow", 1)
        g.ActiveTexture(0x84C1)
        g.BindTexture(TEX, self.pyramid[0][1][1])
        g.ActiveTexture(0x84C0)
        g.BindTexture(TEX, world.scene[1])
        g.DrawArrays(4, 0, 3)
