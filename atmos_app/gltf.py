"""Read self-contained Blender GLBs. Validate byte ranges before any GPU upload."""

import bisect
import hashlib
import itertools
import json
import math
import os
import struct
from functools import lru_cache
from pathlib import Path

MAX_BYTES = 128 << 20
MODES = ("static", "wind", "water", "light", "float", "spin", "freeze", "hidden")
EFFECTS = (
    "animation",
    "wind",
    "water",
    "lights",
    "float",
    "spin",
    "clouds",
    "fog",
    "rain",
    "fireflies",
    "drift",
    "exhaust",
    "twinkle",
    "streetlights",
)
DEFAULTS = {effect: effect not in ("rain", "fireflies", "drift") for effect in EFFECTS}
IDENTITY = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def unit(a):
    length = math.sqrt(dot(a, a)) or 1
    return tuple(x / length for x in a)


def product(a, b):
    if a is IDENTITY:
        return b
    return tuple(sum(a[r + 4 * k] * b[k + 4 * col] for k in range(4)) for col in range(4) for r in range(4))


def point(m, xyz):
    x, y, z = xyz
    return tuple(m[j] * x + m[j + 4] * y + m[j + 8] * z + m[j + 12] for j in range(3))


def transform(node):
    if "matrix" in node:
        return tuple(node["matrix"])
    a, b, d = node.get("translation", (0, 0, 0))
    u, v, w = node.get("scale", (1, 1, 1))
    x, y, z, q = node.get("rotation", (0, 0, 0, 1))
    return (
        (1 - 2 * y * y - 2 * z * z) * u,
        2 * (x * y + q * z) * u,
        2 * (x * z - q * y) * u,
        0,
        2 * (x * y - q * z) * v,
        (1 - 2 * x * x - 2 * z * z) * v,
        2 * (y * z + q * x) * v,
        0,
        2 * (x * z + q * y) * w,
        2 * (y * z - q * x) * w,
        (1 - 2 * x * x - 2 * y * y) * w,
        0,
        a,
        b,
        d,
        1,
    )


def require(condition, message="Malformed GLB data. Re-export as uncompressed glTF Binary."):
    if not condition:
        raise ValueError(message)


def seq(doc, name):
    data = doc.get(name, [])
    require(isinstance(data, list))
    return data


def item(values, index):
    require(type(index) is int and 0 <= index < len(values))
    return values[index]


def vector(values, n):
    require(len(values) == n and all(math.isfinite(v) and abs(v) < 1e12 for v in values))
    return tuple(values)


def location(key):
    import re

    from . import scenes

    if not re.fullmatch(r"[a-z0-9-]{1,64}\.glb", key):
        raise ValueError("Invalid 3D asset key.")
    path = scenes.ASSETS / "models" / key
    if not path.is_file():
        path = scenes.HOME / "models" / key
    if not path.is_file():
        raise ValueError(f"Model {key} is missing. Import the GLB first.")
    return path


def read_file(path):
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "Use a GLB under 128 MiB.")
    return data


def parse(data):
    try:
        return Model(data)
    except (
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        struct.error,
        OverflowError,
        RecursionError,
    ) as exc:
        raise ValueError("Invalid GLB. Use Blender’s glTF Binary export with compression off.") from exc


@lru_cache(maxsize=2)
def load(key):
    return parse(read_file(location(key)))


def import_scene(path):
    from . import scenes

    path = Path(path)
    data = read_file(path)
    model = parse(data)
    key = hashlib.sha256(data).hexdigest() + ".glb"
    folder = scenes.HOME / "models"
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / key).exists():
        import tempfile

        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name, folder / key)
    return scenes.validate(scene_for_model(path.stem[:72] or "3D scene", key, model))


def plain_scene(name, key, model):
    return {
        "name": name,
        "aspect": model.aspect,
        "background": {"colors": ["#263051", "#ed9471"]},
        "layers": [{"type": "world", "model": key, "label": "3D environment"}],
    }


def scene_for_model(name, key, model):
    scene = plain_scene(name, key, model)
    if model.projection:
        scene["layers"][0].update(rain=True, fireflies=True, label="Projected scene")
        scene["weather"] = {"seed": 920, "wind": 0.21, "gusts": 0.74}
        scene["focus"] = 0.74
        scene["background"] = {"colors": ["#0e1c36", "#05070e"]}
        if model.projection.simulated:
            scene["layers"][0].update(label="Live simulation")
        if model.projection.baked:
            scene["weather"].update(model.projection.weather)
    return scene


def prepared(scene):
    """A prepared wallpaper owns its camera, textures and simulation controls."""
    world = next((layer for layer in scene["layers"] if layer["type"] == "world"), None)
    return world is not None and load(world["model"]).projection is not None


def restore_legacy_import(scene):
    # 0.2.0 treated prepared GLBs like plain Blender geometry. Only recognize
    # its exact, untouched draft. Never write to disk or replace custom edits.
    if len(scene["layers"]) == 1 and prepared(scene):
        key = scene["layers"][0]["model"]
        model = load(key)
        if scene == plain_scene(scene["name"], key, model):
            from . import scenes

            return scenes.validate(scene_for_model(scene["name"], key, model))
    return scene


class Model:
    def __init__(self, blob):
        magic, version, total, jn, jtype = struct.unpack_from("<4s4I", blob)
        require(
            magic == b"glTF"
            and version == 2
            and total == len(blob)
            and jtype == 0x4E4F534A
            and jn <= 16 << 20,
            "Choose an uncompressed glTF 2.0 Binary (.glb) file.",
        )
        doc = self.doc = json.loads(blob[20 : 20 + jn])
        size, kind = struct.unpack_from("<2I", blob, 20 + jn)
        require(kind == 0x4E4942 and 28 + jn + size <= total)
        require(
            len(doc["buffers"]) == 1
            and "uri" not in doc["buffers"][0]
            and not any("uri" in image for image in doc.get("images", [])),
            "Use a single GLB with embedded textures and buffers.",
        )
        require(not doc.get("skins"), "Skinned meshes are not supported yet. Export rigid objects.")
        require(
            not set(doc.get("extensionsRequired", [])).intersection(
                {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"}
            ),
            "Disable Draco, Meshopt and KTX compression before exporting.",
        )
        self.binary = blob[28 + jn : 28 + jn + size]
        self.nodes = seq(doc, "nodes")
        require(0 < len(self.nodes) <= 8192, "Use between 1 and 8192 scene nodes.")
        self.order, self.base, self.modes, self.names = [], {}, {}, {}
        self.camera = None
        self.aspect = 16 / 9
        self.tracks = {}
        self.lights = {}
        lights = doc.get("extensions", {}).get("KHR_lights_punctual", {}).get("lights", [])
        self.primitives = {}
        self.bounds = {}
        self.models = {}
        lower = [math.inf] * 3
        upper = [-math.inf] * 3
        triangles = 0
        scene = item(doc["scenes"], doc.get("scene", 0))
        roots = scene["nodes"]
        pending = [(i, None, 0) for i in reversed(roots)]
        while pending:
            i, parent, level = pending.pop()
            node = item(self.nodes, i)
            require(i not in self.base and level < 128)
            self.order.append((i, parent))
            name = node.get("name", f"Object {i}")
            require(isinstance(name, str))
            self.names[i] = name[:120]
            prefix = name.lower().split("_", 1)[0].split(".", 1)[0]
            self.modes[i] = prefix if prefix in MODES else "static"
            local = self.base[i] = vector(transform(node), 16)
            matrix = self.models[i] = product(self.models.get(parent, IDENTITY), local)
            light = node.get("extensions", {}).get("KHR_lights_punctual")
            if light is not None and len(self.lights) < 8:
                src = item(lights, light["light"])
                if src.get("type") == "point":
                    self.lights[i] = (
                        max(0.0, min(100.0, src.get("intensity", 1) / 3500)),
                        vector(src.get("color", [1, 1, 1]), 3),
                    )
            if "camera" in node and self.camera is None:
                cam = item(doc["cameras"], node["camera"])
                if "perspective" in cam:
                    self.camera = i
                    settings = cam["perspective"]
                    self.fov = max(0.1, min(2.7, settings["yfov"]))
                    self.aspect = max(0.3, min(4, settings.get("aspectRatio", self.aspect)))
            if "mesh" in node:
                mesh = node["mesh"]
                if mesh not in self.primitives:
                    self.mesh(mesh)
                lo, hi, amount = self.bounds[mesh]
                triangles += amount
                require(triangles <= 2_000_000, "Reduce the scene to two million triangles or fewer.")
                for xyz in itertools.product(*zip(lo, hi)):
                    for axis, value in enumerate(point(matrix, xyz)):
                        upper[axis] = max(upper[axis], value)
                        lower[axis] = min(lower[axis], value)
            pending.extend((child, i, level + 1) for child in reversed(node.get("children", [])))
        require(triangles > 0, "No visible triangle meshes found in the exported scene.")
        self.center = tuple((a + b) / 2 for a, b in zip(lower, upper))
        self.radius = max(0.001, math.dist(lower, upper) * 0.5)
        self.duration = 0
        self.animation()
        self.images = {}
        for primitives in self.primitives.values():
            for primitive in primitives:
                texture = primitive["texture"]
                if texture is not None:
                    self.add_image(texture)
        self.projection = None
        extras = scene.get("extras")
        if isinstance(extras, dict) and "driftProjection" in extras:
            from .projection import Projection

            self.projection = Projection(self, extras["driftProjection"])
        require(len(self.images) <= 64, "Use up to 64 base-color textures.")

    def add_image(self, texture):
        image = item(self.doc["images"], texture)
        require(image["mimeType"] in ("image/png", "image/jpeg"), "Use PNG or JPEG textures.")
        start, size, _ = self.view(image["bufferView"])
        self.images[texture] = (start, size)

    def view(self, index):
        view = item(self.doc["bufferViews"], index)
        start, size, stride = [view.get(k, 0) for k in ("byteOffset", "byteLength", "byteStride")]
        require(
            all(type(i) is int and i >= 0 for i in (start, size, stride))
            and view.get("buffer", 0) == 0
            and size > 0
            and start + size <= len(self.binary)
        )
        return start, size, stride

    def accessor(self, index, allowed, components):
        spec = item(self.doc["accessors"], index)
        require("sparse" not in spec and "bufferView" in spec, "Use dense mesh and animation data.")
        start, length, stride = self.view(spec["bufferView"])
        kind, count, offset = spec["componentType"], spec["count"], spec.get("byteOffset", 0)
        n = {"VEC4": 4, "VEC3": 3, "VEC2": 2, "SCALAR": 1}[spec["type"]]
        require(kind in allowed and n in components and type(count) is int and 0 < count <= 6_000_000)
        unit_size = {5121: 1, 5123: 2, 5125: 4, 5126: 4}[kind]
        stride = stride or n * unit_size
        require(
            type(offset) is int
            and offset >= 0
            and n * unit_size <= stride <= 252
            and (start + offset) % unit_size == 0
            and stride % unit_size == 0
            and offset + (count - 1) * stride + n * unit_size <= length
        )
        return (start + offset, count, n, kind, stride, bool(spec.get("normalized")))

    def mesh(self, index):
        parts = self.primitives[index] = []
        low = [math.inf] * 3
        high = [-math.inf] * 3
        amount = 0
        for primitive in item(self.doc["meshes"], index)["primitives"]:
            require(
                primitive.get("mode", 4) == 4, "Triangulate exported meshes and exclude points and lines."
            )
            attribs = primitive["attributes"]
            pos = attribs["POSITION"]
            spec = item(self.doc["accessors"], pos)
            attrs = {0: self.accessor(pos, (5126,), (3,))}
            for slot, name, dims in [(1, "NORMAL", (3,)), (2, "TEXCOORD_0", (2,)), (3, "COLOR_0", (3, 4))]:
                if name in attribs:
                    attrs[slot] = self.accessor(attribs[name], (5126, 5121, 5123), dims)
                    require(attrs[slot][1] == attrs[0][1])
            for axis, val in enumerate(vector(spec["min"], 3)):
                low[axis] = min(low[axis], val)
            for axis, val in enumerate(vector(spec["max"], 3)):
                high[axis] = max(high[axis], val)
            count = attrs[0][1]
            indices = None
            if "indices" in primitive:
                indices = self.accessor(primitive["indices"], (5121, 5123, 5125), (1,))
                origin, count, _, component, stride, _ = indices
                require(stride == {5121: 1, 5123: 2, 5125: 4}[component])
                data = memoryview(self.binary)[origin : origin + count * stride]
                require(
                    max(data.cast({5121: "B", 5123: "H", 5125: "I"}[component])) < attrs[0][1],
                    "An index references a missing vertex.",
                )
            require(count % 3 == 0)
            amount += count // 3
            mat = item(self.doc["materials"], primitive["material"]) if "material" in primitive else {}
            pbr = mat.get("pbrMetallicRoughness", {})
            texture = None
            if "baseColorTexture" in pbr:
                texture = item(self.doc["textures"], pbr["baseColorTexture"]["index"])["source"]
            parts.append(
                {
                    "attrs": attrs,
                    "count": count,
                    "indices": indices,
                    "base": vector(pbr.get("baseColorFactor", [1] * 4), 4),
                    "emission": vector(mat.get("emissiveFactor", [0] * 3), 3),
                    "rough": vector([pbr.get("roughnessFactor", 1)], 1)[0],
                    "texture": texture,
                    "cutoff": mat.get("alphaCutoff", 0.5) if mat.get("alphaMode") == "MASK" else 0.05,
                }
            )
        self.bounds[index] = low, high, amount

    def samples(self, index, n):
        start, count, _, _, stride, _ = self.accessor(index, (5126,), (n,))
        require(count <= 100000)
        return [
            vector(struct.unpack_from("<" + "f" * n, self.binary, start + i * stride), n)
            for i in range(count)
        ]

    def animation(self):
        for anim in self.doc.get("animations", []):
            for channel in anim["channels"]:
                target = channel["target"]
                node, field = target.get("node"), target["path"]
                if node not in self.base or field not in ("translation", "scale", "rotation"):
                    continue
                sampler = item(anim["samplers"], channel["sampler"])
                mode = sampler.get("interpolation", "LINEAR")
                times = [v[0] for v in self.samples(sampler["input"], 1)]
                values = self.samples(sampler["output"], 4 if field == "rotation" else 3)
                if mode == "CUBICSPLINE":
                    values = values[1::3]
                require(len(times) == len(values) and all(b > a for a, b in itertools.pairwise(times)))
                self.duration = max(self.duration, times[-1])
                self.tracks.setdefault(node, {})[field] = (times, values, mode)

    def pose(self, t, settings):
        result = {}
        effects = {}
        overrides = settings.get("objects", {})
        for i, parent in self.order:
            mode = overrides.get(str(i), self.modes[i])
            if effects.get(parent) == "hidden":
                mode = "hidden"
            effects[i] = mode
            local = self.base[i]
            if mode != "freeze" and i in self.tracks and settings["animation"] and self.duration > 0:
                node = dict(self.nodes[i])
                for field, (times, values, interp) in self.tracks[i].items():
                    now = t % self.duration
                    a = max(0, bisect.bisect_right(times, now) - 1)
                    value = values[a]
                    if a + 1 < len(times) and interp != "STEP":
                        f = max(0, (now - times[a]) / (times[a + 1] - times[a]))
                        other = values[a + 1]
                        if field == "rotation" and dot(value, other) < 0:
                            other = tuple(-v for v in other)
                        value = tuple(x * (1 - f) + y * f for x, y in zip(value, other))
                        if field == "rotation":
                            value = unit(value)
                    node[field] = value
                local = transform(node)
            if mode == "spin" and settings["spin"]:
                angle = t * 0.45
                local = product(local, transform({"rotation": (0, math.sin(angle), 0, math.cos(angle))}))
            matrix = product(result.get(parent, IDENTITY), local)
            if mode == "float" and settings["float"]:
                matrix = (
                    *matrix[:13],
                    matrix[13] + math.sin(t * 1.35) * self.radius * 0.00035,
                    *matrix[14:],
                )
            result[i] = matrix
        return result, effects


LABELS = {
    "animation": "Blender animation",
    "wind": "Wind",
    "water": "Water ripples",
    "lights": "Lanterns & glow",
    "float": "Buoyancy",
    "spin": "Rotation",
    "clouds": "Clouds",
    "fog": "Distance haze",
    "rain": "Rain",
    "fireflies": "Fireflies",
    "drift": "Camera drift",
    "camera": "Blender camera",
    "exhaust": "Exhaust",
    "twinkle": "City lights",
}


def effect_label(layer, name):
    if layer["type"] == "world":
        projection = load(layer["model"]).projection
        if projection and name in projection.controls:
            return projection.controls[name]
    return LABELS.get(name, name.capitalize())


def controls(layer):
    model = load(layer["model"])
    if model.projection:
        return list(model.projection.controls)
    modes = {layer.get("objects", {}).get(str(i), mode) for i, mode in model.modes.items()}
    fields = ["rain", "clouds", "fog", "fireflies", "lights", "drift"]
    fields.extend(k for k in ("wind", "water", "float", "spin") if k in modes)
    if model.tracks:
        fields.append("animation")
    return fields


def inspect_model(key):
    model = load(key)
    if model.projection:
        return {
            "model": key,
            "camera": model.camera,
            "nodes": [{"index": i, "name": name, "mode": "static"} for i, name in model.names.items()],
            "controls": model.projection.controls,
            "usage": "Fixed camera projection. Toggle each listed effect with world.<name>.",
        }
    return {
        "model": key,
        "nodes": [{"index": i, "name": name, "mode": model.modes[i]} for i, name in model.names.items()],
        "camera": model.camera,
        "point_lights": len(model.lights),
        "duration": model.duration,
        "modes": list(MODES),
        "usage": "Set objects on the world layer, mapping string node indices to modes. Toggle a simulation with world.rain, world.wind, world.lights or another effect name.",
    }
