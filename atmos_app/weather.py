"""A seeded wind field and the living parts of a scene.

Motion runs on scene time. The same seed reproduces the same preview without
a looping timeline or a dependency on the display refresh rate.
"""

import math
import os
from functools import lru_cache
from random import Random

import cairo

from .scenes import WEATHER


def random_at(key):
    """Stable integer hash, including negative time and space coordinates."""
    key = (key ^ (key >> 16)) * 0x45D9F3B & 0xFFFFFFFF
    key = (key ^ (key >> 16)) * 0x45D9F3B & 0xFFFFFFFF
    return (key ^ (key >> 16)) / 4294967296


def noise(seed, t):
    k = math.floor(t)
    f = t - k
    a = random_at(seed + k)
    return (a + (random_at(seed + k + 1) - a) * f * f * (3 - 2 * f)) * 2 - 1


class Wind:
    def __init__(self, scene):
        params = {k: spec["default"] for k, spec in WEATHER.items()}
        params.update(scene.get("weather", {}))
        self.bias, self.gusts, self.seed = params["wind"], params["gusts"], params["seed"]
        self.distances = [0.0]

    def velocity(self, t):
        return self.bias + self.gusts * (
            noise(self.seed, t / 3.5)
            + 0.45 * noise(self.seed + 200, t / 1.1)
            + 0.12 * noise(self.seed + 500, t / 0.37)
        )

    def distance(self, t):
        # Integrate in fixed, shared quarter-second samples. Store just one
        # accumulated distance per second, not the history of rendered frames.
        whole = int(t)
        while len(self.distances) <= whole:
            start = len(self.distances) - 1
            delta = sum(self.velocity(start + (i + 0.5) / 4) for i in range(4)) / 4
            self.distances.append(self.distances[-1] + delta)
        fraction = t - whole
        return (
            self.distances[whole]
            + sum(self.velocity(whole + fraction * (i + 0.5) / 4) for i in range(4)) * fraction / 4
        )


class Flock:
    """Fixed-step steering. Birds seek a wandering center and avoid close neighbors."""

    def __init__(self, layer, seed):
        self.seed = seed
        self.count = layer["count"]
        self.reset(0)

    def reset(self, step):
        rng = Random(self.seed + step)
        self.step = step
        self.birds = [
            (
                rng.uniform(-0.32, 0.32),
                rng.uniform(-0.25, 0.25),
                rng.uniform(0.06, 0.18),
                rng.uniform(-0.1, 0.1),
            )
            for _ in range(self.count)
        ]

    def advance(self, t, wind):
        target = int(t * 30)
        if target < self.step or target - self.step > 900:
            self.reset(max(0, target - 300))
        while self.step < target:
            now = self.step / 30
            gust = wind.velocity(now)
            tx = 0.33 * noise(self.seed + 700, now * 0.16)
            ty = 0.22 * noise(self.seed + 300, now * 0.3)
            next_birds = []
            for i, (x, y, vx, vy) in enumerate(self.birds):
                ax = 0.40 * (tx - x) + 0.045 * gust + 0.06 * noise(self.seed + i * 31, now)
                ay = 0.45 * (ty - y) + 0.1 * noise(self.seed + i * 43, now * 0.65)
                for ox, oy, ovx, ovy in self.birds:
                    dx, dy = x - ox, y - oy
                    d = dx * dx + dy * dy * 0.18
                    if 0 < d < 0.008:
                        ax += (ovx - vx) * 0.25
                        ay += (ovy - vy) * 0.15
                        if d < 0.0025:
                            repulsion = 13 * (1 - d / 0.0025)
                            ax += dx * repulsion
                            ay += dy * repulsion
                vx = max(-0.24, min(0.24, 0.987 * vx + ax / 30))
                vy = max(-0.25, min(0.25, 0.98 * vy + ay / 30))
                next_birds.append((x + vx / 30, y + vy / 30, vx, vy))
            self.birds = next_birds
            self.step += 1

    def draw(self, ctx, layer, t, w, h, wind):
        self.advance(t, wind)
        for i, (x, y, vx, vy) in enumerate(self.birds):
            phase = i * 5.3
            glide = noise(self.seed + i * 77, t * 0.58)
            lift = 0.32 + (0.06 if glide > 0 else 0.59) * math.sin(t * (10 + i * 0.23) + phase)
            length = layer["size"] * h * (0.009 + 0.006 * random_at(i + 36))
            ctx.save()
            ctx.translate(w * (layer["x"] + x * layer["width"]), h * (layer["y"] + y * layer["height"]))
            ctx.rotate(max(-0.55, min(0.55, 1.7 * vy + vx)))
            ctx.scale(length, length)
            for side in (-1, 1):
                ctx.move_to(0, 0.13)
                ctx.curve_to(0.24 * side, -0.1, 0.46 * side, -lift, side, -lift)
                ctx.curve_to(0.45 * side, -lift - 0.15, 0.19 * side, -0.2, 0, -0.018)
            ctx.fill()
            ctx.restore()


class Forest:
    """Each pine has a flexible trunk with separately hinged, irregular boughs."""

    @staticmethod
    def canopy(branches, pixels):
        """Rasterize small groups of needles once, then articulate the joints."""
        groups = []
        for base in range(0, len(branches), 10):
            for side in (1, -1):
                chunk = [branch for branch in branches[base : base + 10] if branch[1] == side]
                u = sum(branch[0] for branch in chunk) / len(chunk)
                reach = max(branch[2] for branch in chunk)
                width = math.ceil((reach * 1.35 + 0.04) * pixels)
                height = math.ceil((reach * 1.65 + 0.18) * pixels)
                surface = cairo.ImageSurface(cairo.FORMAT_A8, width, height)
                ctx = cairo.Context(surface)
                ctx.translate(0.02 * pixels, height / 2)
                ctx.scale(pixels, pixels)
                for level, _, length, angle, tips in chunk:
                    ctx.save()
                    ctx.translate(0, u - level)
                    ctx.scale(length, length)
                    ctx.rotate(angle)
                    for point in tips:
                        ctx.line_to(*point)
                    ctx.fill()
                    ctx.restore()
                if side < 0:
                    mirrored = cairo.ImageSurface(cairo.FORMAT_A8, width, height)
                    ctx = cairo.Context(mirrored)
                    ctx.translate(width, 0)
                    ctx.scale(-1, 1)
                    ctx.set_source_surface(surface)
                    ctx.paint()
                    surface = mirrored
                groups.append((u, side, surface))
        return groups

    def __init__(self, layer, seed, viewport_height):
        rng = Random(seed)
        self.trees = []
        for i in range(layer["count"]):
            u = (i + rng.uniform(0.18, 0.82)) / layer["count"] if layer["count"] > 1 else 0.5
            scale = layer["size"] * (rng.uniform(0.48, 1.1) if layer["count"] > 1 else 1)
            branches = []
            for j in range(76):
                side = (-1) ** j
                height = (j + rng.random()) / 76
                length = (1.02 - height) ** 0.8 * rng.uniform(0.075, 0.2)
                angle = rng.uniform(-0.22, 0.18) - 0.46 * height
                tips = []
                for k in range(15):
                    p = k / 15
                    tips.append((p, -rng.uniform(0.05, 0.25) * (1 - p)))
                tips.append((1.0, -0.14))
                for k in range(14, -1, -1):
                    p = k / 15
                    tips.append((p, rng.uniform(0.12, 0.58) * (1 - p)))
                branches.append((height, side, length, angle, tips))
            pixels = max(80, min(1300, round(viewport_height * scale)))
            self.trees.append(
                (layer["x"] + (u - 0.5) * layer["width"], scale, pixels, self.canopy(branches, pixels))
            )

    def draw(self, ctx, layer, t, w, h, wind):
        for x, scale, pixels, groups in self.trees:
            ctx.save()
            ctx.translate(w * x, h * layer["y"])
            ctx.scale(h * scale, h * scale)
            # Taller tips follow the gust later and bend further than the base.
            local = t - x * 0.75
            flex = layer["flex"]
            low = wind.velocity(local) * flex
            high = wind.velocity(local - 0.42 * scale) * flex
            flutter = (wind.velocity(local - 0.18) - wind.velocity(local - 0.33)) * flex

            def bend(u, low=low, high=high):
                return u * u * 0.095 * (low + (high - low) * u)

            for s in (1, -1):
                for j in range(21):
                    u = j / 20 if s == 1 else 1 - j / 20
                    ctx.line_to(bend(u) + s * 0.012 * (1 - u), -u)
            ctx.fill()
            ctx.restore()
            for u, side, surface in groups:
                # Resolve each flexible joint in screen space. Integer mask origins
                # avoid resampling hundreds of small branches on each frame.
                pivot = (0.16 * low + flutter * math.sin(u * 12) * 0.25) * side
                ratio = h * scale / pixels
                px = w * x + h * scale * (bend(u) - side * 0.02)
                py = (
                    h * (layer["y"] - u * scale)
                    + (pivot * surface.get_width() * 0.33 - surface.get_height() / 2) * ratio
                )
                if side < 0:
                    px -= surface.get_width() * ratio
                if abs(1 - ratio) < 0.025:
                    ctx.mask_surface(surface, round(px), round(py))
                else:
                    ctx.save()
                    ctx.translate(px, py)
                    ctx.scale(ratio, ratio)
                    ctx.mask_surface(surface, 0, 0)
                    ctx.restore()


@lru_cache(maxsize=4)
def cloud_map(seed):
    """Build one tile of seamless multi-scale density, sampled at different speeds."""
    import numpy as np
    from PIL import Image

    rng = np.random.default_rng(seed)
    field = np.zeros((512, 1024), dtype=np.float32)
    for octave in range(7):
        n = 4 << octave
        tile = rng.normal(size=(n, n * 2)).astype("f")
        padded = Image.fromarray(np.pad(tile, 2, mode="wrap"))
        scaled = padded.resize((1024, 512), Image.Resampling.BICUBIC, box=(2, 2, n * 2 + 2, n + 2))
        field += np.asarray(scaled) * 0.59**octave
    return field


class Clouds:
    """Advect and reshape cloud density. Sample a second offset for self-shadow."""

    def __init__(self, seed):
        self.seed = seed
        self.frame = None
        self.surface = None

    def draw(self, ctx, layer, t, w, h, wind, color, shadow):
        width = min(480, w)
        height = max(2, round(h * layer["height"] * width / w))
        frame = int(t * 8)
        if self.frame != frame and os.name == "nt":
            from .windows_media import clouds

            params = (t, wind.distance(t), 1 / layer["size"], layer["coverage"], *color, *shadow)
            self.surface = clouds(self.seed, width, height, params)
            self.frame = frame
        elif self.frame != frame:
            import numpy as np

            self.frame = frame
            field = cloud_map(self.seed)
            y = np.linspace(0, 1, height, dtype="f")[:, None]
            x = np.linspace(-0.5, 0.5, width, dtype="f")[None, :]
            distance = wind.distance(t)
            scale = 1 / layer["size"]
            u = x * (490 + y * y * 325) * scale
            v = y * (325 + y**3 * 170) * scale

            def sample(a, b):
                # Bilinear samples between grid cells avoid stepping on slow gusts.
                i, j = np.floor(a).astype("i"), np.floor(b).astype("i")
                fx, fy = a - i.astype("f"), b - j.astype("f")
                r, s, p, q = i & 1023, (i + 1) & 1023, j & 511, (j + 1) & 511
                return (1 - fy) * ((1 - fx) * field[p, r] + fx * field[p, s]) + fy * (
                    (1 - fx) * field[q, r] + fx * field[q, s]
                )

            density = (
                sample(u - distance * 6 - t * 1.5, v)
                + 0.6 * sample(u * 1.8 - distance * 7 + 86, v * 1.9 + 0.7 * t)
                + (layer["coverage"] - 0.55) * 5
            )
            alpha = np.clip(density * 2.5 + 0.45, 0, 1) * np.clip(9 * (1 - y), 0, 1)
            lighting = np.clip(0.96 - density * 0.34 - 0.29 * np.roll(density, -4, axis=0), 0, 1)
            pixels = np.empty((height, width, 4), dtype="uint8")
            pixels[:, :, 3] = alpha * 255
            for channel in range(3):
                pixels[:, :, 2 - channel] = (
                    (shadow[channel] + lighting * (color[channel] - shadow[channel])) * alpha * 255
                )
            self.surface = cairo.ImageSurface.create_for_data(pixels, cairo.FORMAT_ARGB32, width, height)
        ctx.save()
        ctx.scale(w / width, h * layer["height"] / height)
        ctx.set_source_surface(self.surface)
        ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
        ctx.paint_with_alpha(layer["opacity"])
        ctx.restore()
