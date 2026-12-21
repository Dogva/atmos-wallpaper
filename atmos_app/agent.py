"""Local MCP tools. One newline-delimited JSON-RPC message per stdio line."""

import base64
import io
import json
import os
import sys
from pathlib import Path

from jsonschema import Draft7Validator

from . import __version__, gltf, player, scenes
from .cli import listing


def tool(name, description, fields=None, required=()):
    return {
        "name": name,
        "description": description,
        "inputSchema": scenes.object_spec(fields or {}, required),
    }


ID = {"type": "string", "pattern": scenes.ID}
SCENE = {"type": "object", "description": "A scene with name, background, and layers. See scene_fields."}
TOOLS = [
    tool("library", "List saved wallpapers, image keys and desktop status."),
    tool("read_scene", "Read a scene by ID for editing. Layer order is back to front.", {"id": ID}, ["id"]),
    tool(
        "scene_fields",
        "Get available layer types and scene keys, or specify a layer type for its parameters.",
        {"layer": {"enum": list(scenes.KINDS)}},
    ),
    tool(
        "import_model",
        "Import a local Blender GLB and get an editable scene and object numbers for binding simulations.",
        {"path": {"type": "string"}},
        ["path"],
    ),
    tool(
        "model_objects",
        "List nodes and simulation modes for a managed 3D model key.",
        {"model": scenes.KINDS["world"]["model"]},
        ["model"],
    ),
    tool(
        "import_photo",
        "Import a user-supplied local JPEG, PNG or WebP. Returns an unsaved scene ready for effects.",
        {"path": {"type": "string"}},
        ["path"],
    ),
    tool(
        "preview",
        "Render an unsaved scene or saved ID as PNG. Use grid=true to locate objects in a photo. "
        "Set time to compare motion. No desktop changes.",
        {"scene": {"oneOf": [ID, SCENE]}, "time": scenes.number(0, 0, 60), "grid": {"type": "boolean"}},
        ["scene"],
    ),
    tool(
        "save_scene",
        "Validate and save a custom scene. Omit replace to create a copy. Does not apply.",
        {"scene": SCENE, "replace": ID},
        ["scene"],
    ),
    tool(
        "toggle_layer",
        "Toggle by label, type, zero-based index or world.rain, world.water, world.wind, etc. Updates an active wallpaper. "
        "For a starter, saves a new custom copy.",
        {"id": ID, "layer": {"type": "string"}, "visible": {"type": "boolean"}},
        ["id", "layer", "visible"],
    ),
    tool(
        "playback",
        "Control the local desktop. Apply only when the user wants to change their wallpaper.",
        {
            "action": {"enum": ["apply", "status", "pause", "resume", "stop"]},
            "id": ID,
            **(
                {
                    "monitor": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Use a monitor number from status for apply, pause, resume or stop. Omit for all displays.",
                    }
                }
                if os.name == "nt"
                else {}
            ),
        },
        ["action"],
    ),
]


def call(name, args):
    spec = next((item for item in TOOLS if item["name"] == name), None)
    if not spec:
        raise ValueError("Unknown tool")
    error = next(Draft7Validator(spec["inputSchema"]).iter_errors(args), None)
    if error:
        raise ValueError(error.message[:240])
    if name == "library":
        return {"wallpapers": listing(), "images": scenes.image_keys(), "desktop": player.control()}
    if name == "read_scene":
        return scenes.read(args["id"])
    if name == "scene_fields":
        if "layer" in args:
            return scenes.FIELDS[args["layer"]]
        fields = scenes.SCHEMA["properties"]
        return {
            "description": scenes.SCHEMA["description"],
            "required": scenes.SCHEMA["required"],
            "fields": {k: v for k, v in fields.items() if k != "layers"},
            "layers": list(scenes.KINDS),
            "example": scenes.STARTERS["coastal-express"],
            "program": (
                "Optional single Python layer with code defining update(dt, wind) and draw(ctx). "
                "W and H are pixels, rng is a seeded random.Random, ctx is a Cairo context. "
                "The photo surface contains the clean background. Persistent globals, 60 Hz simulation. "
                + (
                    "Windows requires approval in Studio for custom code, which runs with your account permissions."
                    if os.name == "nt"
                    else "The Linux worker has no access to the network or user files."
                )
            ),
        }
    if name == "import_model":
        scene = gltf.import_scene(args["path"])
        return {"scene": scene, "objects": gltf.inspect_model(scene["layers"][0]["model"])}
    if name == "model_objects":
        return gltf.inspect_model(args["model"])
    if name == "import_photo":
        return scenes.photo_scene(Path(args["path"]))
    if name == "preview":
        from .render import Renderer

        value = args["scene"]
        scene = scenes.read(value) if isinstance(value, str) else scenes.validate(value)
        stream = io.BytesIO()
        Renderer(scene, 960, 540).png(stream, args.get("time", 0), args.get("grid", False))
        return stream.getvalue()
    if name == "save_scene":
        return {"id": scenes.save(args["scene"], args.get("replace"))}
    if name == "toggle_layer":
        return player.toggle(args["id"], args["layer"], args["visible"])
    if args["action"] == "apply" and "id" not in args:
        raise ValueError("An ID is required to apply a scene.")
    return player.control(args["action"], args.get("id"), args.get("monitor"))


def reply(request):
    if not isinstance(request, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in request:
        return None
    result = {"jsonrpc": "2.0", "id": request["id"]}
    method, params = request.get("method"), request.get("params", {})
    if method == "initialize":
        versions = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        version = params.get("protocolVersion")
        result["result"] = {
            "protocolVersion": version if version in versions else versions[-1],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "atmos", "version": __version__},
        }
    elif method == "ping":
        result["result"] = {}
    elif method == "tools/list":
        result["result"] = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            value = call(params["name"], params.get("arguments", {}))
            if isinstance(value, bytes):
                content = {
                    "type": "image",
                    "data": base64.b64encode(value).decode(),
                    "mimeType": "image/png",
                }
            else:
                content = {"type": "text", "text": json.dumps(value, ensure_ascii=False)}
            result["result"] = {"content": [content]}
        except Exception as exc:  # noqa: BLE001 - convert tool failures to MCP errors
            result["result"] = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        result["error"] = {"code": -32601, "message": "Unknown method"}
    return result


def serve():
    from .render import load_font

    load_font()
    for line in sys.stdin:
        try:
            response = reply(json.loads(line))
        except (ValueError, TypeError, AttributeError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Invalid message"},
            }
        if response:
            print(json.dumps(response), flush=True)
