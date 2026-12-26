"""Atmos's public scene format and local, file-based library."""

import ast
import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from jsonschema import Draft7Validator

from . import gltf, playback

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
if os.name == "nt":
    DATA = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")
else:
    DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
HOME = Path(os.environ.get("ATMOS_HOME") or DATA / "drift").resolve()
CLI = ROOT / ("atmos-cli.exe" if os.name == "nt" else "atmos")
IMAGES = HOME / "images"
SAVED = HOME / "scenes"
STARTERS = json.loads((ASSETS / "scenes.json").read_text(encoding="utf-8"))
# Optional locally bundled scenes can travel with a portable player.
featured = ASSETS / "featured.json"
if featured.is_file():
    STARTERS = {**json.loads(featured.read_text(encoding="utf-8")), **STARTERS}
KOI_SOURCE = (ROOT / "examples/koi-pond.py").read_text(encoding="utf-8")
ID = r"^[a-z0-9][a-z0-9-]{0,63}$"
COLOR = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$", "default": "#ffffff"}
IMAGE = {
    "type": "string",
    "pattern": r"^[a-z0-9-]+\.(jpg|png)$",
    "description": "Image key from the library or import-image.",
}


def number(default, lo=0, hi=1):
    return {"type": "number", "minimum": lo, "maximum": hi, "default": default}


def object_spec(fields, required=()):
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": fields,
        "required": list(required),
    }


POSITION = {"x": number(0.5), "y": number(0.5)}
SPEED = {"speed": number(1, 0, 4)}
PARTICLES = {
    **POSITION,
    "width": number(1, 0.01),
    "height": number(1, 0.01),
    "count": {"type": "integer", "minimum": 1, "maximum": 600, "default": 90},
    "size": number(1, 0.1, 4),
    **SPEED,
}
# The masks and light positions in each simulation are authored for this plate.
LANDSCAPES = {
    "beacon.jpg": ("water", "clouds"),
    "platform.jpg": ("clouds", "mist", "lights", "foliage", "puddles", "rain"),
    "orbit.jpg": ("clouds", "mist"),
}
LANDSCAPE_EFFECTS = dict.fromkeys(effect for fields in LANDSCAPES.values() for effect in fields)
KINDS = {
    "landscape": {
        "image": {
            "enum": list(LANDSCAPES),
            "description": "Artwork with a matching procedural simulation.",
        },
        **{key: {"type": "boolean", "default": True} for key in LANDSCAPE_EFFECTS},
        **SPEED,
    },
    **{name: PARTICLES for name in ["fireflies", "snow", "rain", "petals", "stars", "glints"]},
    "ripples": PARTICLES,
    "beacon": {**POSITION, "size": number(1, 0.05, 3), **SPEED},
    "aurora": {
        **POSITION,
        "width": number(1, 0.01),
        "height": number(0.4, 0.01),
        "shadow": {**COLOR, "default": "#9564ff"},
        **SPEED,
    },
    "meteors": {
        **POSITION,
        "width": number(1, 0.01),
        "height": number(0.4, 0.01),
        "size": number(1, 0.1, 4),
        **SPEED,
    },
    "birds": {
        **PARTICLES,
        "count": {"type": "integer", "minimum": 1, "maximum": 32, "default": 9},
        "width": number(0.86, 0.1),
        "height": number(0.42, 0.1),
        "y": number(0.32),
    },
    "clouds": {
        "coverage": number(0.54),
        "shadow": {**COLOR, "default": "#8a85ab"},
        "size": number(1, 0.3, 3),
        "height": number(0.75, 0.08),
        **SPEED,
    },
    "trees": {
        **POSITION,
        "width": number(1, 0.01),
        "y": number(1),
        "count": {"type": "integer", "minimum": 1, "maximum": 20, "default": 6},
        "size": number(0.5, 0.05, 1.5),
        "flex": number(0.8, 0, 2),
        **SPEED,
    },
    "glow": {**POSITION, "size": number(0.35, 0.01, 2), **SPEED},
    "orb": {**POSITION, "size": number(0.15, 0.01, 2)},
    "waves": {"y": number(0.5), "size": number(1, 0.1, 3), **SPEED},
    "hills": {"y": number(0.65), "size": number(1, 0.1, 3)},
    "text": {
        "text": {"type": "string", "maxLength": 160, "default": "Hello"},
        **POSITION,
        "size": number(0.09, 0.01, 0.6),
    },
    "clock": {
        "format": {"enum": ["24h", "12h", "date"], "default": "24h"},
        **POSITION,
        "size": number(0.16, 0.01, 0.6),
    },
    "image": {"image": IMAGE, **POSITION, "size": number(0.5, 0.01, 3)},
    "cutout": {
        "points": {
            "type": "array",
            "minItems": 3,
            "maxItems": 256,
            "items": {"type": "array", "minItems": 2, "maxItems": 2, "items": number(0)},
            "description": "Restore the background inside this polygon of normalized [x, y] coordinates.",
        }
    },
    "program": {
        "code": {
            "type": "string",
            "minLength": 1,
            "maxLength": 24000,
            "description": "Python defining update(dt, wind) and draw(ctx). Globals W, H, rng, cairo and the original background photo.",
        },
        **SPEED,
    },
    "tint": {},
    "world": {
        "model": {
            "type": "string",
            "pattern": r"^[a-z0-9-]{1,64}\.glb$",
            "description": "Managed GLB key from import_model",
        },
        "objects": {
            "type": "object",
            "patternProperties": {"^[0-9]{1,6}$": {"enum": list(gltf.MODES)}},
            "additionalProperties": False,
            "default": {},
        },
        "camera": {"type": "boolean", "default": True},
        "yaw": number(0, -180, 180),
        "pitch": number(0, -80, 80),
        "zoom": number(1, 0.25, 4),
        "sun": number(-8.4, -180, 180),
        "elevation": number(0.155, 0.01, 1.5),
        **{k: {"type": "boolean", "default": default} for k, default in gltf.DEFAULTS.items()},
        "density": number(1, 0, 3),
        "humidity": number(0.72, 0, 1),
        "idle": number(1, 0.3, 2.5),
        "headlight_power": number(1, 0, 2),
        "streetlight_power": number(1, 0, 2),
        **SPEED,
    },
}
KINDS["rain"] = {**PARTICLES, "splashes": {"type": "boolean", "default": False}, "ground": number(0.65)}
FIELDS = {
    kind: {
        **props,
        **({} if kind in ("image", "program", "cutout", "world", "landscape") else {"color": COLOR}),
        "opacity": number(0.35 if kind in ("tint", "glow") else 1),
        "visible": {"type": "boolean", "default": True},
        "label": {"type": "string", "maxLength": 48, "default": ""},
    }
    for kind, props in KINDS.items()
}
for kind in ("birds", "trees"):
    FIELDS[kind]["color"] = {**COLOR, "default": "#101727"}
WEATHER = {
    "wind": number(0.15, -1, 1),
    "gusts": number(0.85),
    "seed": {"type": "integer", "minimum": 1, "maximum": 99999, "default": 42},
}
BACKGROUND = {
    "oneOf": [
        object_spec({"image": IMAGE}, ["image"]),
        object_spec(
            {
                "colors": {"type": "array", "items": COLOR, "minItems": 2, "maxItems": 3},
                "angle": number(90, 0, 360),
            },
            ["colors"],
        ),
    ]
}
REQUIRED_FIELDS = {
    "landscape": ["image"],
    "world": ["model"],
    "image": ["image"],
    "program": ["code"],
    "cutout": ["points"],
}
SCHEMA = object_spec(
    {
        "name": {"type": "string", "minLength": 1, "maxLength": 72, "pattern": r"\S"},
        "background": BACKGROUND,
        "weather": object_spec(WEATHER),
        "focus": number(0.5),
        "aspect": number(16 / 9, 0.3, 4),
        "layers": {
            "type": "array",
            "maxItems": 24,
            "items": {
                "oneOf": [
                    object_spec(
                        {"type": {"const": kind}, **fields}, ["type", *REQUIRED_FIELDS.get(kind, [])]
                    )
                    for kind, fields in FIELDS.items()
                ]
            },
        },
    },
    ["name", "background", "layers"],
)
SCHEMA["description"] = (
    "Layers are painted back to front. Coordinates and opacity range from 0 to 1. "
    "Sizes for text, images and radii are fractions of canvas height. "
    "Particle size, terrain height and wave amplitude are multipliers. "
    "Weather drives trees, sky and flight. Negative wind blows left. Set speed to 0 for a still layer. Colors are #RRGGBB."
)
VALIDATOR = Draft7Validator(SCHEMA)


def expanded(layer):
    return {**{k: spec.get("default") for k, spec in FIELDS[layer["type"]].items()}, **layer}


def first_exposed_layer(scene):
    """Fully opaque RGB layers hide all earlier content, even when scaled."""
    for index in reversed(range(len(scene["layers"]))):
        layer = scene["layers"][index]
        if (
            layer["type"] in ("world", "landscape")
            and layer.get("visible", True)
            and layer.get("opacity", 1) == 1
        ):
            return index
    return 0


def motion(scene):
    """The minimum update frequency needed by the visible layers."""
    rate = "still"
    for layer in scene["layers"][first_exposed_layer(scene):]:
        if not layer.get("visible", True) or layer.get("opacity") == 0:
            continue
        if layer["type"] == "landscape" and not any(
            layer.get(key, True) for key in LANDSCAPES[layer["image"]]
        ):
            continue
        if layer["type"] == "clock":
            rate = "clock"
        if layer["type"] == "world" and not any(
            layer.get(k, gltf.DEFAULTS[k]) for k in gltf.controls(layer)
        ):
            continue
        if "speed" in KINDS[layer["type"]] and layer.get("speed", 1):
            return "animated"
    return rate


def image_path(key):
    if not re.fullmatch(IMAGE["pattern"], key):
        raise ValueError("Invalid image key")
    if key.endswith(".jpg"):
        bundled = ASSETS / "wallpapers" / key
        if bundled.is_file():
            return bundled
    # Saved edits of retired starters may have the original JPEG in the local library.
    path = IMAGES / key
    if not path.is_file():
        raise ValueError(f"Image {key} is missing. Import it first.")
    return path


def image_keys():
    bundled = {s["background"]["image"] for s in STARTERS.values() if "image" in s["background"]}
    return sorted(bundled) + sorted(p.name for p in IMAGES.glob("*.png"))


def add_image(path):
    """Decode a local raster once, manage our own copy, and keep transparency."""
    IMAGES.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        from .windows_media import image_png

        data = image_png(Path(path))
        key = hashlib.sha256(data).hexdigest() + ".png"
        with tempfile.NamedTemporaryFile(dir=IMAGES, delete=False) as tmp:
            tmp.write(data)
        os.replace(tmp.name, IMAGES / key)
        return key
    from PIL import Image, ImageOps

    try:
        with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as img:
            if img.width * img.height > 36_000_000:
                raise ValueError("Please use an image under 36 megapixels.")
            img = ImageOps.exif_transpose(img).convert("RGBA")
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Could not import this PNG, JPEG or WebP image. {exc}") from exc
    with tempfile.NamedTemporaryFile(dir=IMAGES, delete=False) as tmp:
        img.save(tmp, "PNG", compress_level=2)
        tmp.seek(0)
        key = hashlib.file_digest(tmp, "sha256").hexdigest() + ".png"
    os.replace(tmp.name, IMAGES / key)
    return key


def validate(scene):
    # JSON Schema's number checks alone do not reject NaN.
    json.dumps(scene, allow_nan=False)
    error = next(VALIDATOR.iter_errors(scene), None)
    if error:
        path = list(error.path)
        if path and path[0] == "layers" and error.validator == "oneOf" and isinstance(error.instance, dict):
            kind = error.instance.get("type")
            if not isinstance(kind, str) or kind not in FIELDS:
                raise ValueError(f"layers[{path[1]}].type must be one of {', '.join(KINDS)}")
            error = next(e for e in error.context if e.schema_path[0] == list(KINDS).index(kind))
        raise ValueError(f"{error.json_path}: {error.message[:250]}")
    for layer in scene["layers"]:
        if layer["type"] == "world":
            model = gltf.load(layer["model"])
            if any(int(key) not in model.names for key in layer.get("objects", {})):
                raise ValueError(
                    "A simulation refers to a missing 3D object. Check the model object numbers."
                )
        if layer["type"] == "program":
            try:
                ast.parse(layer["code"])
            except SyntaxError as exc:
                raise ValueError(f"SyntaxError at line {exc.lineno}: {exc.msg}") from exc
        if "count" in layer:
            layer["count"] = int(layer["count"])
    if "seed" in scene.get("weather", {}):
        scene["weather"]["seed"] = int(scene["weather"]["seed"])
    if sum(layer["type"] == "landscape" for layer in scene["layers"]) > 1:
        raise ValueError("Use one simulated landscape per scene.")
    if sum(layer["type"] == "world" for layer in scene["layers"]) > 1:
        raise ValueError("Use one 3D environment per scene.")
    if sum(layer["type"] == "program" for layer in scene["layers"]) > 1:
        raise ValueError("Only one program can run in a scene.")
    for layer in [scene["background"], *scene["layers"]]:
        if "image" in layer:
            image_path(layer["image"])
    return scene


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2, allow_nan=False)
        tmp.write("\n")
    os.replace(tmp.name, path)


def scene_path(key):
    if not re.fullmatch(ID, key):
        raise ValueError("Invalid wallpaper ID")
    return SAVED / f"{key}.json"


def read(key):
    if key in STARTERS:
        return validate(json.loads(json.dumps(STARTERS[key])))
    path = scene_path(key)
    if not path.is_file():
        raise ValueError(f"No wallpaper named {key}")
    scene = validate(json.loads(path.read_text(encoding="utf-8")))
    return gltf.restore_legacy_import(scene)


def library():
    items = {}
    for path in sorted(SAVED.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            items[path.stem] = read(path.stem)
        except (ValueError, OSError):
            continue  # One damaged file must not disable the rest of the library.
    items.update(STARTERS)
    return items


def save(scene, key=None):
    validate(scene)
    if key is None:
        slug = re.sub("[^a-z0-9]+", "-", scene["name"].lower()).strip("-")[:48] or "scene"
        key = f"{slug}-{uuid.uuid4().hex[:8]}"
    elif key in STARTERS or not scene_path(key).is_file():
        raise ValueError("Only an existing custom wallpaper can be replaced.")
    write_json(scene_path(key), scene)
    return key


def add_prepared(scene):
    """Reuse an unchanged import. Reimporting after edits keeps both versions."""
    for key, saved in library().items():
        if scene == saved:
            return key
    return save(scene)


def frame_limit(prefs, battery=False, *, visibility=playback.CLEAR, asleep=False):
    if asleep or (prefs.get("auto_pause", True) and visibility == playback.COVERED):
        return 0
    fps = max(1, min(playback.DEFAULT_FPS, int(prefs.get("fps", playback.DEFAULT_FPS))))
    if prefs.get("auto_pause", True) and visibility == playback.PARTIAL:
        fps = min(fps, playback.BACKGROUND_FPS)
    return min(fps, 10 if battery else 15) if prefs.get("low_impact", False) else fps


def settings():
    path = HOME / "settings.json"
    defaults = {
        "fps": playback.DEFAULT_FPS,
        "auto_pause": True,
        "low_impact": False,
        "favorites": [],
        "selected": next(iter(STARTERS)),
    }
    if path.is_file():
        return {**defaults, **json.loads(path.read_text(encoding="utf-8"))}
    return defaults


def program_scene(name, code):
    return validate(
        {
            "name": name,
            "background": {"colors": ["#153548", "#041420"]},
            "layers": [{"type": "program", "code": code}],
        }
    )


def photo_scene(path):
    return validate(
        {"name": path.stem[:72], "background": {"image": add_image(path)}, "aspect": 16 / 9, "layers": []}
    )
