"""Fixed-camera Blender projections. Only geometry, textures and bounded emitters come from the GLB."""

import math

from . import gltf
from .gltf import item, require, seq
from .world import DEPTH, TEX, vp


def coordinates(values, dimensions=3):
    require(isinstance(values, list) and len(values) == dimensions)
    require(all(type(x) in (int, float) and -10000 < x < 10000 for x in values))
    return tuple(map(float, values))


class Projection:
    def __init__(self, model, data):
        require(isinstance(data, dict) and data["version"] in (1, 2, 3, 4) and model.camera is not None)
        self.simulated = data["version"] >= 2
        self.layered = data["version"] >= 3  # see bluehour.py
        self.baked = data["version"] == 4
        self.shift = coordinates(data["shift"], 2)
        require(max(map(abs, self.shift)) < 1)
        self.sky_edge = float(data["skyEdge"])
        require(0.05 < self.sky_edge < 1)
        self.surfaces = seq(data, "surfaces")
        require(len(self.surfaces) == 3)
        for i in self.surfaces:
            require("mesh" in item(model.nodes, i) and i in model.models)
        self.maps = {}
        maps = ("plate", "sky", "canopy", "mask", "flex")
        if self.layered:
            maps = ("back", "front", "head", "sheen", "mask", "motion", "shell")
        if self.baked:
            # Each atlas contains direct illumination and in-scattered light.
            maps = ("back", "front", "head", "sheen", "mask", "motion", "headAtlas", "streetAtlas")
            self.weather = data.get("weather", {})
            require(isinstance(self.weather, dict))
        for key in maps if self.simulated else (*maps, "beams", "lamps"):
            index = data["maps"][key]
            model.add_image(index)
            self.maps[key] = index
        self.linear_maps = {self.maps[k] for k in ("mask", "flex", "motion", "shell") if k in self.maps}

        def points(key, limit, n=3):
            values = seq(data, key)
            require(len(values) <= limit)
            return [coordinates(p, n) for p in values]

        self.lamps = points("lamps", 8)
        self.beams = points("beams", 8)
        self.exhaust = points("exhaust", 2)
        require(len(self.exhaust) in (0, 2))
        self.drips = points("drips", 64, 4)
        patches = seq(data, "patches")
        require(len(patches) <= 16)
        self.patches = []
        for quad in patches:
            require(isinstance(quad, list) and len(quad) == 4)
            self.patches.extend(coordinates(p) for p in quad)
        self.controls = {
            "rain": "Rain & splashes",
            "clouds": "Moving clouds",
            "wind": "Wind in the trees",
            "water": "Wet reflections",
            "fog": "Streetlight mist",
            "lights": "Headlight beams",
            "fireflies": "Lamp moths",
            "exhaust": "Exhaust vapor",
            "twinkle": "City lights",
        }
        if not self.exhaust:
            self.controls.pop("exhaust")
        if not self.lamps:
            self.controls.pop("fireflies")
        if self.simulated:
            self.controls.update(
                clouds="Storm clouds",
                lights="Headlights",
                fog="Mist",
                streetlights="Streetlights",
                twinkle="City windows",
            )
            self.bounds = points("bounds", 4)
            self.spots = points("spots", 4, 4)
            require(len(self.bounds) == len(self.spots) == 4 and len(self.patches) == 20)
            require(len(self.lamps) == len(self.beams) == len(self.exhaust) == 2)
        if self.simulated and not self.layered:
            self.horizon = points("horizon", 1024, 2)
            self.tree = data["treeMesh"]
            require("mesh" in item(model.nodes, self.tree) and self.tree in model.models)
            require(len(self.horizon) >= 2 and all(0 <= u <= 1 and 0 <= v <= 1 for u, v in self.horizon))
            require(all(a[0] < b[0] for a, b in zip(self.horizon, self.horizon[1:])))

        # Blender's lens shift is absent from standard glTF. Use the original
        # projection for the depth meshes, light positions and all emitters.
        m = model.models[model.camera]
        axes = [gltf.unit(m[i : i + 3]) for i in (0, 4, 8)]
        self.eye = m[12:15]
        self.right, self.up, self.back = axes
        self.tangent = math.tan(model.fov * 0.5)
        if self.simulated:
            require(
                0.02 < self.tangent < 5 and 0.1 <= self.eye[1] <= 100 and max(map(abs, self.eye)) < 10000
            )
        self.vp = vp((self.eye, *axes), 16, self.tangent, model.aspect, self.shift)

    def render(self, world, t, wind):
        layer, g, model = world.layer, world.gl, world.model
        bend = wind.velocity(t) if layer["wind"] else 0.0
        travel = wind.distance(t) if layer["wind"] else 0.0

        def common(u):
            u("vp", *self.vp)
            u("t", float(t))
            u("seed", float(world.seed))
            u("bend", float(bend))
            u("travel", float(travel))
            u("eye", *self.eye)
            u("rightDir", *self.right)
            u("backDir", *self.back)
            u("resolution", float(world.width), float(world.height))
            for name in self.controls:
                u(name, bool(layer[name]))

        world.begin(world.scene)
        g.Enable(DEPTH)
        u = g.program("projection.vert", "projection.frag")
        common(u)
        u("skyEdge", self.sky_edge)
        u("density", float(layer["density"]))
        if self.exhaust:
            u("outlet", *self.exhaust[0])
            u("flow", *self.exhaust[1])
        else:
            u("exhaust", False)
        for slot, (name, key) in enumerate(self.maps.items()):
            g.ActiveTexture(0x84C0 + slot)
            g.BindTexture(TEX, world.textures[key])
            u(name + "Map", slot)
        g.ActiveTexture(0x84C0)
        for role, index in enumerate(self.surfaces):
            u("surface", role)
            u("model", *model.models[index])
            for vao, part in world.meshes[model.nodes[index]["mesh"]]:
                g.BindVertexArray(vao)
                world.draw_mesh(part)

        if not (layer["rain"] or layer["fireflies"] and self.lamps):
            return
        u = g.program("shower.vert", "shower.frag")
        common(u)
        u("aspectFov", self.tangent * model.aspect, self.tangent)
        u("shift", *self.shift)
        for name, values in (
            ("lamp", self.lamps),
            ("beam", self.beams),
            ("patchPoint", self.patches),
            ("drip", self.drips),
        ):
            u(name + "Count", len(values))
            for i, p in enumerate(values):
                u(f"{name}[{i}]", *p)
        g.Enable(0x0BE2)
        g.BlendFunc(0x0302, 1)
        g.DepthMask(0)
        g.BindVertexArray(world.empty)

        def particles(kind, amount):
            u("kind", kind)
            g.DrawArrays(4, 0, 6 * amount)

        if layer["rain"] and layer["density"]:
            density = layer["density"]
            particles(0, round(14700 * density))
            particles(1, round(710 * density) * 4)
            if self.patches:
                particles(2, round(18 * len(self.patches) / 4 * density) * 5)
                particles(5, round(70 * len(self.patches) / 4 * density))
            if self.drips:
                particles(3, len(self.drips))
        if layer["fireflies"] and self.lamps:
            particles(4, len(self.lamps) * round(21 * layer["density"]))
