"""Depth-tested GLB scenes, planar reflections, weather and an offscreen Cairo target."""

import ctypes as c
import functools
import math
import operator
import os
from weakref import WeakValueDictionary

import cairo

from . import gl, gltf

TEX, FBO, DEPTH = 0x0DE1, 0x8D40, 0x0B71


def camera(model, matrices, layer, t, aspect):
    # Keep the original optical axis and vertical field of view of a Blender camera.
    if model.camera is not None and layer["camera"]:
        m = matrices[model.camera]
        right, up, back = [gltf.unit(m[i : i + 3]) for i in (0, 4, 8)]
        eye = m[12:15]
        fov = model.fov
        span = max(0.001, math.dist(eye, model.center))
    else:
        right, up, back = (1, 0, 0), (0, 0.98058, -0.196116), (0, 0.196116, 0.98058)
        fov = 0.77
        span = model.radius * 2.85 / min(1.0, aspect)
        eye = tuple(x + b * span for x, b in zip(model.center, back))
    yaw = math.radians(layer["yaw"])
    pitch = math.radians(layer["pitch"])
    if layer["drift"]:
        yaw += 0.015 * math.sin(t * 0.173) + 0.005 * math.sin(t * 0.313)
        pitch += 0.006 * math.cos(t * 0.23)
    pivot = tuple(v - b * span for v, b in zip(eye, back))

    def rotate(a, b, angle):
        co, si = math.cos(angle), math.sin(angle)
        return tuple(x * co - y * si for x, y in zip(a, b)), tuple(x * si + y * co for x, y in zip(a, b))

    right, back = rotate(right, back, yaw)
    up, back = rotate(up, back, pitch)
    eye = tuple(x + b * span for x, b in zip(pivot, back))
    return (eye, right, up, back), span, math.tan(fov * 0.5) / layer["zoom"]


def vp(view, span, tangent, aspect, shift=(0, 0)):
    eye, x, y, z = view
    transform = (
        *functools.reduce(operator.iadd, ([a, b, d, 0] for a, b, d in zip(x, y, z)), []),
        -gltf.dot(eye, x),
        -gltf.dot(eye, y),
        -gltf.dot(eye, z),
        1,
    )
    near, far = span * 0.001, span * 120
    proj = (
        1 / (tangent * aspect),
        0,
        0,
        0,
        0,
        1 / tangent,
        0,
        0,
        -shift[0],
        -shift[1],
        -(far + near) / (far - near),
        -1,
        0,
        0,
        -2 * far * near / (far - near),
        0,
    )
    return gltf.product(proj, transform)


def mirrored(view, level):
    return tuple((x, (level * 2 if i == 0 else 0) - y, z) for i, (x, y, z) in enumerate(view))


def texture_data(data):
    if os.name == "nt":
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, GLib

        reader = GdkPixbuf.PixbufLoader.new_with_type("png" if data.startswith(b"\x89PNG") else "jpeg")
        reader.connect(
            "size-prepared", lambda loader, w, h: loader.set_size(1, 1) if w * h > 16_777_216 else None
        )
        try:
            reader.write(data)
            reader.close()
        except GLib.Error as exc:
            raise ValueError("Invalid embedded image.") from exc
        image = reader.get_pixbuf()
        if not image.get_has_alpha():
            image = image.add_alpha(False, 0, 0, 0)
        return image.get_width(), image.get_height(), image.get_pixels()
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as source:
        gltf.require(source.width * source.height <= 16_777_216, "Use textures up to 16 megapixels.")
        return source.width, source.height, source.convert("RGBA").tobytes()


class Resources:
    def __init__(self, g):
        self.gl = g
        self.resources = []

    def new(self, kind):
        value = gl.U()
        getattr(self.gl, "Gen" + kind)(1, c.byref(value))
        gltf.require(value.value, "Could not allocate OpenGL resources.")
        self.resources.append((kind, value))
        return value.value

    def __del__(self):
        if getattr(self, "resources", None):
            with self.gl.current():
                for kind, value in reversed(self.resources):
                    getattr(self.gl, "Delete" + kind)(1, c.byref(value))

    def texture(self, w, h, internal, fmt, values, data=None):
        g = self.gl
        tex = self.new("Textures")
        g.BindTexture(TEX, tex)
        g.TexImage2D(TEX, 0, internal, w, h, 0, fmt, values, data)
        g.TexParameteri(TEX, 0x2801, 0x2703 if data else 0x2601)
        g.TexParameteri(TEX, 0x2800, 0x2601)
        if data:
            g.GenerateMipmap(TEX)
        else:
            g.TexParameteri(TEX, 0x2802, 0x812F)
            g.TexParameteri(TEX, 0x2803, 0x812F)
        return tex


class Geometry(Resources):
    """Share immutable meshes and textures while another monitor or preview needs them."""

    def __init__(self, g, model):
        super().__init__(g)
        self.meshes = {}
        self.textures = {}
        buffer = self.new("Buffers")
        g.BindBuffer(0x8892, buffer)
        # Camera projections can contain many megabytes of PNGs after just
        # a few triangles. Keep trailing images out of the vertex buffer.
        end = 0
        for parts in model.primitives.values():
            for part in parts:
                for attr in [*part["attrs"].values(), part["indices"]]:
                    if attr:
                        offset, count, _, _, stride, _ = attr
                        end = max(end, offset + count * stride)
        data = model.binary[:end]
        g.BufferData(0x8892, len(data), data, 0x88E4)
        pixels = 0
        for key, (start, size) in model.images.items():
            tw, th, data = texture_data(model.binary[start : start + size])
            pixels += tw * th
            gltf.require(pixels <= 48_000_000, "Reduce the total size of embedded textures.")
            projection = model.projection
            linear = projection and key in projection.linear_maps
            self.textures[key] = self.texture(tw, th, 0x8058 if linear else 0x8C43, 0x1908, 0x1401, data)
            if projection:
                g.TexParameteri(TEX, 0x2802, 0x812F)
                g.TexParameteri(TEX, 0x2803, 0x812F)
        for index, parts in model.primitives.items():
            self.meshes[index] = []
            for part in parts:
                vao = self.new("VertexArrays")
                g.BindVertexArray(vao)
                g.BindBuffer(0x8893, buffer)
                for slot, (offset, _, size, dtype, stride, normalized) in part["attrs"].items():
                    g.EnableVertexAttribArray(slot)
                    g.VertexAttribPointer(slot, size, dtype, normalized, stride, offset)
                self.meshes[index].append((vao, part))
        g.BindVertexArray(0)


class Offscreen(Resources):
    def target(self, w, h, depth=True, hdr=False):
        g = self.gl
        fbo = self.new("Framebuffers")
        g.BindFramebuffer(FBO, fbo)
        color = self.texture(w, h, 0x881A if depth or hdr else 0x8058, 0x1908, 0x1401)
        g.FramebufferTexture2D(FBO, 0x8CE0, TEX, color, 0)
        if depth:
            z = self.texture(w, h, 0x81A6, 0x1902, 0x1405)
            g.FramebufferTexture2D(FBO, 0x8D00, TEX, z, 0)
        gltf.require(g.CheckFramebufferStatus(FBO) == 0x8CD5, "GPU framebuffer unavailable.")
        return fbo, color, w, h

    def begin(self, target):
        fbo, _, w, h = target
        g = self.gl
        g.BindFramebuffer(FBO, fbo)
        g.Viewport(0, 0, w, h)
        g.Disable(DEPTH)
        g.Disable(0x0BE2)
        g.DepthMask(1)
        g.Clear(0x4100)
        g.BindVertexArray(self.empty)

    def readback(self):
        g = self.gl
        self.surface.flush()
        pixels = c.c_ubyte.from_buffer(self.surface.get_data())
        g.ReadPixels(0, 0, self.width, self.height, 0x80E1, 0x1401, c.byref(pixels))
        self.surface.mark_dirty()
        g.BindFramebuffer(FBO, 0)

    def image(self, t, wind):
        if self.last != t:
            with self.gl.current():
                self.frame(t, wind)
            self.last = t
        return self.surface

    def draw(self, ctx, t, wind, w, h, alpha):
        self.image(t, wind)
        ctx.save()
        ctx.scale(w / self.width, h / self.height)
        ctx.set_source_surface(self.surface)
        ctx.get_source().set_extend(cairo.EXTEND_PAD)
        ctx.paint_with_alpha(alpha)
        ctx.restore()


class World(Offscreen):
    def __init__(self, layer, w, h, seed):
        self.layer = layer
        self.model = gltf.load(layer["model"])
        self.seed = seed
        limit = 2560 if self.model.projection else 1920
        scale = min(1.0, limit / max(w, h), math.sqrt(limit * limit * 9 / (16 * w * h)))
        self.width, self.height = max(2, round(w * scale)), max(2, round(h * scale))
        self.surface = cairo.ImageSurface(cairo.FORMAT_RGB24, self.width, self.height)
        super().__init__(gl.context())
        g = self.gl
        with g.current():
            self.scene = self.target(self.width, self.height)
            if not self.model.projection:
                self.reflection = self.target(max(1, self.width // 2), max(1, self.height // 2))
            self.final = self.target(self.width, self.height, False)
            self.empty = self.new("VertexArrays")
            if not hasattr(g, "geometries"):
                g.geometries = WeakValueDictionary()
            self.geometry = g.geometries.get(self.model)
            if self.geometry is None:
                self.geometry = g.geometries[self.model] = Geometry(g, self.model)
            self.meshes = self.geometry.meshes
            self.textures = self.geometry.textures
            g.BindFramebuffer(FBO, 0)
            self.last = None

    def frame(self, t, wind):
        if self.model.projection and self.model.projection.simulated:
            if not hasattr(self, "weather"):
                if self.model.projection.layered:
                    from .bluehour import Weather
                else:
                    from .atmosphere import Weather
                self.weather = Weather(self)
            self.weather.render(self, t, wind)
        elif self.model.projection:
            self.model.projection.render(self, t, wind)
        else:
            self.environment(t, wind)
        g = self.gl
        if hasattr(getattr(self, "weather", None), "finish"):
            self.weather.finish(self)
        else:
            self.begin(self.final)
            u = g.program("screen.vert", "final.frag")
            g.BindTexture(TEX, self.scene[1])
            u("scene", 0)
            u("projected", self.model.projection is not None)
            u("bloom", self.layer["lights"])
            u("stepUV", 1 / self.width, 1 / self.height)
            g.DrawArrays(4, 0, 3)
        self.readback()

    def draw_mesh(self, part):
        if part["indices"]:
            start, count, _, kind, _, _ = part["indices"]
            self.gl.DrawElements(4, count, kind, start)
        else:
            self.gl.DrawArrays(4, 0, part["count"])

    def environment(self, t, wind):
        layer, model, g = self.layer, self.model, self.gl
        matrices, effects = model.pose(t, layer)
        aspect = self.width / self.height
        view, span, tangent = camera(model, matrices, layer, t, aspect)
        theta = math.radians(layer["sun"])
        sun = gltf.unit((math.sin(theta), layer["elevation"], -math.cos(theta)))
        level = next((matrices[i][13] for i, e in effects.items() if e == "water"), None)
        reflected_view = mirrored(view, level or 0.0)
        reflection_vp = vp(reflected_view, span, tangent, aspect)
        advection = wind.distance(t) if layer["wind"] else 0.0
        bend = wind.velocity(t) if layer["wind"] else 0.0

        def common(u, cam):
            u("vp", *vp(cam, span, tangent, aspect))
            for name, value in zip(("eye", "rightDir", "upDir", "backDir"), cam):
                u(name, *value)
            u("sun", *sun)
            u("t", float(t))
            u("aspectFov", tangent * aspect, tangent)
            u("advection", float(advection))
            u("bend", float(bend))
            u("span", float(span))
            u("rain", layer["rain"])

        points = []
        if layer["lights"]:
            for i, light in model.lights.items():
                if effects[i] != "hidden":
                    power, color = light
                    flicker = 0.94 + 0.044 * math.sin(t * 4.6 + i) + 0.023 * math.sin(t * 7.65 + i * 2)
                    points.append((matrices[i][12:15], power * flicker, color))

        def render_pass(cam, mirror):
            self.begin(self.reflection if mirror else self.scene)
            u = g.program("screen.vert", "sky.frag")
            common(u, cam)
            u("clouds", layer["clouds"])
            g.DrawArrays(4, 0, 3)
            g.Enable(DEPTH)
            u = g.program("mesh.vert", "mesh.frag")
            common(u, cam)
            u("albedo", 0)
            u("reflected", 1)
            u("mirror", mirror)
            u("waves", layer["water"])
            u("level", float(level or 0))
            u("reflectedVP", *reflection_vp)
            u("fog", layer["fog"])
            u("lamps", layer["lights"])
            u("numLights", len(points))
            for j, (position, power, color) in enumerate(points):
                u(f"bulbs[{j}]", *position, power)
                u(f"tones[{j}]", *color)
            u("shine", 0.98 + 0.045 * math.sin(3.41 * t) + 0.016 * math.cos(8.2 * t))
            g.ActiveTexture(0x84C1)
            g.BindTexture(TEX, 0 if mirror else self.reflection[1])
            g.ActiveTexture(0x84C0)
            g.VertexAttrib4f(3, 1, 1, 1, 1)
            for i, mat in matrices.items():
                node = model.nodes[i]
                mode = effects[i]
                if "mesh" not in node or mode == "hidden" or mirror and mode == "water":
                    continue
                mesh = node["mesh"]
                u("model", *mat)
                u("wet", mode == "water")
                u("lamp", mode == "light")
                wind_active = mode == "wind" and layer["wind"]
                u("foliage", wind_active)
                if wind_active:
                    lo, hi, _ = model.bounds[mesh]
                    u(
                        "bottom",
                        float(mat[13] + sum(min(a * b, a * d) for a, b, d in zip(mat[1:12:4], lo, hi))),
                    )
                    u("tall", float(sum(abs(a * (b - d)) for a, b, d in zip(mat[1:12:4], lo, hi))))
                for vao, part in self.meshes[mesh]:
                    g.BindVertexArray(vao)
                    u("base", *part["base"])
                    u("emission", *part["emission"])
                    u("rough", float(part["rough"]))
                    u("cutoff", float(part["cutoff"]))
                    u("textured", part["texture"] is not None)
                    g.BindTexture(TEX, self.textures.get(part["texture"], 0))
                    self.draw_mesh(part)

        if level is not None:
            render_pass(reflected_view, True)
        render_pass(view, False)
        if layer["rain"] or layer["fireflies"]:
            u = g.program("particle.vert", "particle.frag")
            common(u, view)
            u("seed", float(self.seed))
            g.Enable(0x0BE2)
            g.BlendFunc(0x0302, 1)
            g.DepthMask(0)
            g.BindVertexArray(self.empty)
            for kind, count in [("rain", 4200), ("fireflies", 175)]:
                if layer[kind]:
                    u("rain", kind == "rain")
                    g.DrawArrays(4, 0, 6 * round(count * layer["density"]))
