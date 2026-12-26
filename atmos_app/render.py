"""Display-independent Cairo renderer shared by the desktop, Studio and PNG exports."""

import ctypes
import math
import os
from datetime import datetime
from functools import lru_cache
from random import Random

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo

from .scenes import ASSETS, expanded, first_exposed_layer, image_path, motion
from .weather import Clouds, Flock, Forest, Wind, noise, random_at


def load_font():
    fc = ctypes.CDLL("libfontconfig-1.dll" if os.name == "nt" else "libfontconfig.so.1")
    fc.FcConfigAppFontAddFile.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
    fc.FcConfigAppFontAddFile(None, bytes(ASSETS / "fonts/Inter.ttf"))


@lru_cache(maxsize=128)
def rgb(hex_color):
    return tuple(int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5))


def picture(key):
    path = image_path(key)
    if path.suffix == ".png":
        return cairo.ImageSurface.create_from_png(str(path))
    if os.name == "nt":
        from .windows_media import jpeg

        return jpeg(path)
    from PIL import Image

    with Image.open(path) as img:
        data = bytearray(img.convert("RGB").tobytes("raw", "BGRX"))
        return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, *img.size)


def draw_image(ctx, surface, x, y, scale, alpha=1):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(scale, scale)
    ctx.set_source_surface(surface, -surface.get_width() / 2, -surface.get_height() / 2)
    ctx.get_source().set_filter(cairo.FILTER_GOOD)
    ctx.paint_with_alpha(alpha)
    ctx.restore()


def backdrop(ctx, bg, w, h):
    if "image" in bg:
        source = picture(bg["image"])
        ctx.set_source_rgb(0.03, 0.04, 0.07)
        ctx.paint()
        draw_image(ctx, source, w / 2, h / 2, max(w / source.get_width(), h / source.get_height()))
        return
    angle = math.radians(bg.get("angle", 90))
    cosine, sine = math.cos(angle), math.sin(angle)
    span = abs(w * cosine) + abs(h * sine)
    dx, dy = span * cosine / 2, span * sine / 2
    paint = cairo.LinearGradient(w / 2 - dx, h / 2 - dy, w / 2 + dx, h / 2 + dy)
    for i, color in enumerate(bg["colors"]):
        paint.add_color_stop_rgb(i / (len(bg["colors"]) - 1), *rgb(color))
    ctx.set_source(paint)
    ctx.paint()


def disc(ctx, x, y, r):
    ctx.arc(x, y, r, 0, math.tau)
    ctx.fill()


@lru_cache(maxsize=12)
def light_mask(r):
    surface = cairo.ImageSurface(cairo.FORMAT_A8, r * 2, r * 2)
    ctx = cairo.Context(surface)
    gradient = cairo.RadialGradient(r, r, 0, r, r, r)
    for stop, power in [(0, 1), (0.32, 0.55), (1, 0)]:
        gradient.add_color_stop_rgba(stop, 1, 1, 1, power)
    ctx.set_source(gradient)
    ctx.paint()
    return surface


def light(ctx, x, y, r, color, alpha):
    radius = max(1, min(1080, round(r)))
    ctx.set_source_rgba(*color, alpha)
    if r > 1080:
        ctx.save()
        ctx.translate(x, y)
        ctx.scale(r / radius, r / radius)
        ctx.mask_surface(light_mask(radius), -radius, -radius)
        ctx.restore()
    else:
        ctx.mask_surface(light_mask(radius), round(x) - radius, round(y) - radius)


def beacon(ctx, x, y, reach, t, color, alpha):
    """Project two opposing lighthouse beams as the lantern rotates."""
    phase = t * 0.78 + 0.4
    dx, dy = math.cos(phase), 0.17 * math.sin(phase)
    length = reach * math.hypot(dx, dy)
    tip = reach * 0.066
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(math.atan2(dy, dx))
    for _ in range(2):
        # Accumulate soft edges from narrow cores to the outside of the cone.
        fade = cairo.LinearGradient(0, 0, length, 0)
        power = alpha * (0.23 + 0.77 * abs(dx))
        for u, k in [(0, 1), (0.38, 0.53), (1, 0)]:
            fade.add_color_stop_rgba(u, *color, k * power * 0.11)
        ctx.set_source(fade)
        for i in range(1, 9):
            half = tip * i / 8
            ctx.move_to(0, 0)
            ctx.line_to(length, -half)
            ctx.line_to(length, half)
            ctx.fill()
        ctx.rotate(math.pi)
    ctx.restore()
    facing = math.sin(phase) ** 24
    light(ctx, x, y, reach * (0.052 + 0.085 * facing), color, alpha * (0.28 + 0.72 * facing))
    light(ctx, x, y, reach * 0.022, (1, 1, 0.91), alpha)


def aurora(ctx, x, y, width, height, t, color, shadow, alpha):
    """Sample narrow, overlapping folds of a moving curtain of light."""
    # Rasterize vertical rays at a bounded resolution even on a 4K desktop.
    cols, rows = max(2, min(640, round(width))), 160
    sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, cols, rows)
    g = cairo.Context(sheet)
    g.set_antialias(cairo.ANTIALIAS_NONE)
    for i in range(cols):
        u = (i + 0.5) / cols
        fold = 7 * u + 0.45 * t + 0.93 * math.sin(10 * u - 0.34 * t)
        curl = math.sin(3 * fold - 0.62 * t + math.sin(21 * u + 0.3 * t))
        base = 0.71 + 0.098 * math.sin(fold) + 0.029 * curl
        strand = 119 * u + 6 * curl + 3 * math.sin(31 * u - t)
        flux = 0.65 + 0.22 * curl + 0.08 * math.sin(strand) + 0.05 * math.sin(2.7 * strand)
        power = alpha * flux * min(1, u * 5, (1 - u) * 5)
        edge = rows * base
        ray = cairo.LinearGradient(0, edge - rows * 0.55, 0, edge + rows * 0.10)
        for pos, tint, strength in [
            (0, shadow, 0), (0.44, shadow, 0.38), (0.76, color, 0.7),
            (0.84, color, 1), (0.91, color, 0.13), (1, color, 0),
        ]:
            ray.add_color_stop_rgba(pos, *tint, strength * power)
        g.set_source(ray)
        g.rectangle(i, 0, 1, rows)
        g.fill()
    ctx.save()
    ctx.translate(x - width / 2, y - height / 2)
    ctx.scale(width / cols, height / rows)
    ctx.set_source_surface(sheet)
    ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
    ctx.paint()
    ctx.restore()


def meteor(ctx, x, y, width, height, t, size, color, alpha, seed):
    # A new trajectory on each pass. The head burns out before the trail.
    event, age = divmod(t + 0.32, 3.6)
    if age >= 1.1:
        return
    u = 0.96 - 0.22 * random_at(seed + int(event) * 2)
    v = 0.05 + 0.22 * random_at(seed + int(event) * 2 + 1)
    dx, dy = -0.64 * width, 0.62 * height
    x += (u - 0.5) * width + age * dx
    y += (v - 0.5) * height + age * dy
    power = alpha * min(1, age * 5, (1.1 - age) * 2.4)
    length = math.hypot(dx, dy) * min(0.48, age)
    if length <= 0:
        return
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(math.atan2(-dy, -dx))
    for thick, strength in [(6, 0.09), (2.6, 0.25), (1.1, 1)]:
        tail = cairo.LinearGradient(0, 0, length, 0)
        tail.add_color_stop_rgba(0, *color, power * strength)
        tail.add_color_stop_rgba(1, *color, 0)
        ctx.set_source(tail)
        ctx.move_to(0, -size * thick)
        ctx.line_to(length, 0)
        ctx.line_to(0, size * thick)
        ctx.fill()
    ctx.restore()
    light(ctx, x, y, 12 * size, color, power * 0.7)
    ctx.set_source_rgba(1, 1, 1, power)
    disc(ctx, x, y, 1.8 * size)


def particles(ctx, layer, t, w, h, color, seeds, wind):
    kind = layer["type"]
    width, height = layer["width"] * w, layer["height"] * h
    left, top = layer["x"] * w - width / 2, layer["y"] * h - height / 2
    gust = wind.velocity(t)
    travel = wind.distance(t) if kind in ("rain", "snow", "petals", "fireflies") else 0
    for i, (u, v, z, phase) in enumerate(seeds):
        depth = 0.35 + z * 0.8
        size = depth * layer["size"] * h / 900
        a = layer["opacity"] * (0.45 + z * 0.55)
        cycle = phase + t * (0.7 + z)
        if kind == "ripples":
            cycle, age = divmod(v + t * (0.65 + 0.36 * z), 1)
            key = wind.seed + i * 7919 + int(cycle) * 2
            ctx.save()
            ctx.translate(left + width * random_at(key), top + height * random_at(key + 1))
            radius = size * 47 * (0.10 + age)
            fade = a * (1 - age) ** 1.35 * min(1, age / 0.07)
            for scale, power in [(0.79, fade), (0.54, fade * 0.46 * min(1, age / 0.29))]:
                ctx.set_source_rgba(*color, power)
                # Construct an ellipse but stroke in screen space so its rim stays legible.
                ctx.save()
                ctx.scale(1, 0.18)
                ctx.arc(0, 0, radius * scale, 0, math.tau)
                ctx.restore()
                ctx.set_line_width(max(0.82, size * 0.91))
                ctx.stroke()
            ctx.restore()
            continue
        if kind == "rain":
            cycle, v = divmod(v + t * depth * 0.88, 1)
            # A fresh starting position on every fall, with a wind-dependent slant.
            drift = travel * depth * 0.88
            if layer["splashes"] and v > 0.81:
                drift -= (v - 0.81) * gust
            u = (u + random_at(i * 7919 + int(cycle)) + drift * 0.13) % 1
            if layer["splashes"]:
                end = layer["ground"] + (1 - layer["ground"]) * random_at(i * 331 + int(cycle))
                if v > 0.81:
                    age = (v - 0.81) / 0.19
                    ctx.save()
                    ctx.translate(left + width * u, top + height * end)
                    ctx.scale(1, 0.27)
                    # A short impact crown followed by two widening rings.
                    spread = size * (1 + age * (9 + z * 9))
                    ctx.set_line_width(max(0.65, size * 1.25))
                    ctx.set_source_rgba(*color, a * (1 - age) ** 1.7)
                    ctx.arc(0, 0, spread, 0, math.tau)
                    ctx.stroke()
                    if age > 0.18:
                        ctx.set_source_rgba(*color, a * (1 - age) * 0.32)
                        ctx.arc(0, 0, spread * 0.63, 0, math.tau)
                        ctx.stroke()
                    ctx.restore()
                    if age < 0.48:
                        for side in (-1, 1):
                            dx = side * age * (12.0 + z * 6) * size
                            dy = -age * (0.48 - age) * 68 * size
                            ctx.set_source_rgba(*color, a * (1 - age * 2))
                            disc(
                                ctx, left + width * u + dx, top + height * end + dy, max(0.44, size * 0.83)
                            )
                    continue
                v = v * end / 0.81
        elif kind in ("snow", "petals"):
            fall, v = divmod(v + t * depth * 0.09, 1)
            u = (u + 0.025 * math.sin(cycle) + 0.064 * depth * travel + random_at(i * 53 + int(fall))) % 1
            a *= min(1, 15 * min(v, 1 - v))
        elif kind == "fireflies":
            v += noise(i * 137 + wind.seed, t * 0.33) * 0.12
            u = (u + noise(i * 83 + wind.seed, t * 0.24) * 0.08 + travel * 0.009 * depth) % 1
        x, y = left + width * u, top + height * v
        if kind == "rain":
            # Taper the tail and give nearer drops a bright, moving tip.
            length = (13 + 14 * z) * size
            dx = length * (gust * 0.15 + math.sin(phase) * 0.023)
            a *= 0.7 + 0.3 * math.sin(phase + v * 4) ** 2
            ctx.set_source_rgba(*color, a * 0.56)
            ctx.set_line_width(max(0.38, 0.83 * size))
            ctx.move_to(x - dx, y - length)
            ctx.line_to(x, y)
            ctx.stroke()
            ctx.set_line_width(max(0.52, 1.12 * size))
            ctx.set_source_rgba(*color, a * 0.78)
            ctx.move_to(x - dx * 0.36, y - length * 0.36)
            ctx.line_to(x, y)
            ctx.stroke()
        elif kind == "petals":
            ctx.save()
            ctx.translate(x, y)
            ctx.rotate(cycle)
            ctx.scale(size, max(0.06, abs(math.sin(cycle * 1.5))) * size)
            ctx.set_source_rgba(*color, a)
            ctx.move_to(-6, 0)
            ctx.curve_to(-1, -4, 6, -3, 6, 0)
            ctx.curve_to(5, 2, -2, 4, -6, 0)
            ctx.fill()
            ctx.restore()
        elif kind == "glints":
            pulse = max(0, math.sin(cycle * 2.4)) ** 4
            if pulse < 0.025:
                continue
            # A glancing reflection stretches along the wave instead of blooming like a lamp.
            x += width * 0.016 * math.sin(phase + t * 0.81)
            ctx.save()
            ctx.translate(x, y)
            ctx.scale(1, 0.19)
            light(ctx, 0, 0, size * (4 + 9 * pulse), color, pulse * a)
            ctx.restore()
        else:
            if kind != "snow":
                a *= 0.58 + 0.42 * math.sin(cycle * 1.4)
            if kind == "fireflies":
                light(ctx, x, y, size * 8, color, a * 0.65)
            ctx.set_source_rgba(*color, a)
            disc(ctx, x, y, size * (1.3 if kind == "stars" else 2.1))


def lettering(ctx, text, size, x, y, color, alpha):
    layout = PangoCairo.create_layout(ctx)
    font = Pango.FontDescription.from_string("Inter Medium")
    font.set_absolute_size(size * Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(text, -1)
    layout.set_alignment(Pango.Alignment.CENTER)
    width, height = layout.get_pixel_size()
    for dy, ink in [(size * 0.025, (0, 0, 0, 0.24 * alpha)), (0, (*color, alpha))]:
        ctx.move_to(x - width / 2, y - height / 2 + dy)
        ctx.set_source_rgba(*ink)
        PangoCairo.show_layout(ctx, layout)


def paint(ctx, layer, elapsed, w, h, data, wind):
    kind = layer["type"]
    x, y = w * layer.get("x", 0.5), h * layer.get("y", 0.5)
    color = rgb(layer.get("color", "#ffffff"))
    a, size = layer["opacity"], layer.get("size", 1)
    t = elapsed * layer.get("speed", 0)
    ctx.set_source_rgba(*color, a)
    if kind in ("world", "landscape"):
        data.draw(ctx, t, wind, w, h, a)
    elif kind == "cutout":
        ctx.save()
        for px, py in layer["points"]:
            ctx.line_to(px * w, py * h)
        ctx.clip()
        ctx.set_source_surface(data)
        ctx.paint_with_alpha(a)
        ctx.restore()
    elif kind == "program":
        data.draw(ctx, t, wind, a)
    elif kind == "clouds":
        data.draw(ctx, layer, t, w, h, wind, color, rgb(layer["shadow"]))
    elif kind in ("trees", "birds"):
        data.draw(ctx, layer, t, w, h, wind)
    elif kind == "image":
        draw_image(ctx, data, x, y, size * h / data.get_height(), a)
    elif kind == "tint":
        ctx.paint()
    elif kind == "orb":
        disc(ctx, x, y, size * h)
    elif kind == "glow":
        light(ctx, x, y, size * h, color, a * (0.77 + 0.23 * noise(97 + int(x), t * 1.6)))
    elif kind == "beacon":
        beacon(ctx, x, y, size * h, t, color, a)
    elif kind == "aurora":
        aurora(ctx, x, y, layer["width"] * w, layer["height"] * h, t, color, rgb(layer["shadow"]), a)
    elif kind == "meteors":
        meteor(ctx, x, y, layer["width"] * w, layer["height"] * h, t, size * h / 900, color, a, wind.seed)
    elif kind == "hills":
        ctx.move_to(0, h)
        for i in range(151):
            u = i / 150
            phase = u * 9 + size * 30
            delta = math.sin(phase) + 0.25 * math.sin(2.6 * phase) + 0.13 * math.sin(6 * phase)
            ctx.line_to(w * u, y + h * 0.09 * size * delta)
        ctx.line_to(w, h)
        ctx.fill()
    elif kind == "waves":
        for i in range(42):
            f = i / 42
            d = h * size
            bend = math.sin(t * 0.7 + f * 2.1 + size * 4)
            ctx.set_line_width(h * (0.001 + f * 0.005))
            ctx.set_source_rgba(*color, a * (0.06 + f**5 * 0.55))
            ctx.move_to(0, y + d * (f * 0.48 - 0.2))
            ctx.curve_to(
                w * 0.45,
                y - d * (0.6 + bend * 0.38),
                w * 0.5,
                y + d * (0.87 - f * 0.32),
                w,
                y - d * (0.2 + bend * 0.26),
            )
            ctx.stroke()
    elif kind in ("text", "clock"):
        text = layer.get("text")
        if kind == "clock":
            fmt = {"24h": "%H:%M", "12h": "%I:%M %p", "date": "%A, %B %-d"}[layer["format"]]
            text = datetime.now().strftime(fmt.replace("%-d", "%#d") if os.name == "nt" else fmt)
        lettering(ctx, text, h * size, x, y, color, a)
    else:
        particles(ctx, layer, t, w, h, color, data, wind)


class Renderer:
    """Cache all static content below the first moving layer at the target size."""

    def __init__(self, scene, width, height, panoramic=False, previous=None):
        aspect = scene.get("aspect", 16 / 9 if panoramic else width / height)
        self.width = max(width, round(height * aspect))
        self.height = max(height, round(width / aspect))
        self.offset = (
            (width - self.width) // 2,
            round((height - self.height) * (scene.get("focus", 0.5) if panoramic else 0.5)),
        )
        self.output_size = (width, height)
        if self.width * self.height > 36_000_000:
            raise ValueError("Choose a smaller output or an aspect closer to the screen.")
        # Skip work hidden by a landscape or world, preserving the original
        # layer numbers for seeded effects and the clean plate for cutouts.
        start = first_exposed_layer(scene)
        layers = scene["layers"][start:]
        needs_photo = any(l["type"] in ("cutout", "program") for l in layers)
        first = layers[:1]
        opaque_animation = (
            first
            and first[0]["type"] in ("world", "landscape")
            and first[0].get("opacity", 1) == 1
            and motion({"layers": first}) == "animated"
        )
        self.base = None
        if needs_photo or not opaque_animation:
            self.base = cairo.ImageSurface(cairo.FORMAT_RGB24, self.width, self.height)
            ctx = cairo.Context(self.base)
            backdrop(ctx, scene["background"], self.width, self.height)
        photo = self.base
        # All compositing after the first moving layer happens on the target.
        # Retain a separate clean plate only if static layers modify the cache.
        if needs_photo and motion({"layers": first}) == "still":
            photo = cairo.ImageSurface(cairo.FORMAT_RGB24, self.width, self.height)
            copy = cairo.Context(photo)
            copy.set_source_surface(self.base)
            copy.paint()
        self.wind = Wind(scene)
        self.dynamic = []
        for index, raw in enumerate(layers, start):
            layer = expanded(raw)
            if not layer["visible"] or not layer["opacity"]:
                continue
            data = None
            seed = self.wind.seed + 172 + index
            if layer["type"] == "landscape":
                from .landscape import Landscape

                data = Landscape(layer, self.width, self.height)
            elif layer["type"] == "world":
                from .world import World

                data = World(layer, self.width, self.height, seed)
                old = getattr(previous, "world", None)
                if old and old.layer["model"] == layer["model"] and old.seed == seed:
                    data.simulation = getattr(old, "simulation", None)
                self.world = data
            elif layer["type"] == "cutout":
                data = photo
            elif layer["type"] == "program":
                if os.name == "nt":
                    from .windows_program import Program
                else:
                    from .program import Program

                data = Program(self.width, self.height, layer["code"], seed, photo)
            elif layer["type"] == "clouds":
                data = Clouds(seed)
            elif layer["type"] == "trees":
                data = Forest(layer, seed, self.height)
            elif layer["type"] == "birds":
                data = Flock(layer, seed)
            elif "count" in layer:
                rand = Random(seed)
                data = [
                    (rand.random(), rand.random(), rand.random(), rand.random() * math.tau)
                    for _ in range(layer["count"])
                ]
            elif layer["type"] == "image":
                data = picture(layer["image"])
            if self.dynamic or motion({"layers": [layer]}) != "still":
                self.dynamic.append((layer, data))
            else:
                paint(ctx, layer, 0, self.width, self.height, data, self.wind)
        if opaque_animation:
            self.base = None  # Cutouts and scripts retain the photo themselves.

    def draw(self, ctx, seconds):
        ctx.save()
        ctx.translate(*self.offset)
        if self.base is not None:
            ctx.set_source_surface(self.base)
            ctx.paint()
        for layer, data in self.dynamic:
            paint(ctx, layer, seconds, self.width, self.height, data, self.wind)
        ctx.restore()

    def frame(self, seconds):
        frame = cairo.ImageSurface(cairo.FORMAT_RGB24, *self.output_size)
        self.draw(cairo.Context(frame), seconds)
        return frame

    def desktop_frame(self, seconds, previous=None):
        """Borrow an exact-size surface for Windows presentation, without a second copy."""
        if self.output_size == (self.width, self.height):
            if not self.dynamic:
                return self.base
            if self.base is None and len(self.dynamic) == 1:
                layer, source = self.dynamic[0]
                if (source.width, source.height) == self.output_size:
                    return source.image(seconds * layer["speed"], self.wind)
        if previous is None:
            return self.frame(seconds)
        self.draw(cairo.Context(previous), seconds)
        return previous

    def png(self, path, seconds=0, grid=False):
        frame = self.frame(seconds)
        if grid:
            ctx = cairo.Context(frame)
            w, h = self.output_size
            ctx.set_line_width(1)
            ctx.set_font_size(max(10, h / 43))
            for i in range(1, 10):
                ctx.set_source_rgba(0.1, 1, 0.85, 0.72)
                ctx.move_to(w * i / 10, 0)
                ctx.rel_line_to(0, h)
                ctx.move_to(0, h * i / 10)
                ctx.rel_line_to(w, 0)
                ctx.stroke()
                for x, y in [(w * i / 10, 0), (0, h * i / 10)]:
                    ctx.set_source_rgba(0, 0, 0, 0.8)
                    ctx.rectangle(x, y, h / 15, h / 25)
                    ctx.fill()
                    ctx.set_source_rgb(1, 1, 1)
                    ctx.move_to(x + 3, y + h * 0.03)
                    ctx.show_text(str(i / 10))
        frame.write_to_png(path if hasattr(path, "write") else str(path))
