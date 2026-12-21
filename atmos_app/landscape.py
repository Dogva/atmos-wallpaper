"""Real-time simulations matched to the three illustrated landscapes."""

import cairo

from . import gl, scenes
from .world import FBO, TEX, Offscreen, texture_data

SHADERS = {"beacon.jpg": "cape.frag", "platform.jpg": "station.frag", "orbit.jpg": "valley.frag"}


class Landscape(Offscreen):
    def __init__(self, layer, w, h):
        self.layer = layer
        self.last = None
        scale = min(1.0, 2560 / max(w, h), (3686400 / (w * h)) ** 0.5)
        self.width, self.height = max(2, round(w * scale)), max(2, round(h * scale))
        self.surface = cairo.ImageSurface(cairo.FORMAT_RGB24, self.width, self.height)
        super().__init__(gl.context())
        g = self.gl
        tw, th, rgba = texture_data(scenes.image_path(layer["image"]).read_bytes())
        with g.current():
            self.empty = self.new("VertexArrays")
            self.final = self.target(self.width, self.height, False)
            self.photo = self.texture(tw, th, 0x8058, 0x1908, 0x1401, rgba)
            for axis in (0x2802, 0x2803):
                g.TexParameteri(TEX, axis, 0x812F)  # Clamp to the edge of the plate.
            g.BindFramebuffer(FBO, 0)

    def frame(self, t, wind):
        g = self.gl
        self.begin(self.final)
        key = self.layer["image"]
        u = g.program("screen.vert", SHADERS[key])
        g.ActiveTexture(0x84C0)
        g.BindTexture(TEX, self.photo)
        u("photo", 0)
        u("res", self.width, self.height)
        u("t", float(t))
        u("wind", float(wind.velocity(t)))
        u("travel", float(wind.distance(t)))
        u("opacity", 1.0)  # Cairo applies layer opacity when compositing.
        for field in scenes.LANDSCAPES[key]:
            u("show_" + field, self.layer[field])
        g.DrawArrays(4, 0, 3)
        self.readback()
