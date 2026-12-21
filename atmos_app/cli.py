"""The local command-line interface for users and coding agents."""

import argparse
import json
import os
import sys
from pathlib import Path

from . import gltf, player, scenes


def source(value):
    if value == "-":
        return scenes.validate(json.load(sys.stdin))
    if value.lower().endswith(".glb"):
        return gltf.import_scene(value)
    if value.endswith(".py"):
        path = Path(value)
        return scenes.program_scene(path.stem.replace("-", " ").title(), path.read_text())
    if value.endswith(".json"):
        return scenes.validate(json.loads(Path(value).read_text()))
    return scenes.read(value)


def main():
    # Explorer forwards the dropped file as a single argument to Atmos.exe.
    if len(sys.argv) == 2 and sys.argv[1].lower().endswith(".glb"):
        from .ui import run

        return run(Path(sys.argv[1]))
    parser = argparse.ArgumentParser(
        prog="atmos", description="Atmos wallpaper studio. No arguments opens the editor."
    )
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("list", help="List wallpaper IDs, names and motion modes")
    sub.add_parser("images", help="List available image keys")
    sub.add_parser("schema", help="Print the scene JSON Schema")
    sub.add_parser("show", help="Read a saved scene").add_argument("id")
    for cmd in ["apply", "status", "pause", "resume", "stop"]:
        p = sub.add_parser(cmd, help=f"Desktop playback: {cmd}")
        if cmd == "apply":
            p.add_argument("id")
        if cmd != "status" and os.name == "nt":
            p.add_argument("--monitor", type=int, help="Display number from status. Omit for all monitors.")
    sub.add_parser("import-image", help="Copy an image into the library").add_argument("path", type=Path)
    sub.add_parser("photo", help="Import a photo and output editable scene JSON").add_argument(
        "path", type=Path
    )
    sub.add_parser("model", help="Import a self-contained Blender GLB as a scene").add_argument(
        "path", type=Path
    )
    sub.add_parser("objects", help="List the 3D object numbers and motion modes of a scene").add_argument(
        "source"
    )
    p = sub.add_parser("toggle", help="Toggle effect by type, label or zero-based index")
    p.add_argument("id")
    p.add_argument("layer")
    p.add_argument("state", choices=["on", "off"])
    for cmd, desc in [
        ("validate", "Check a scene"),
        ("save", "Save a new scene or update a custom scene"),
        ("render", "Render one frame to a PNG file"),
    ]:
        p = sub.add_parser(cmd, help=desc)
        p.add_argument("source", help="Wallpaper ID, .glb, .json or .py file, or - for JSON on stdin")
        if cmd == "save":
            p.add_argument("--replace", metavar="ID", help="Explicitly update this custom scene")
        if cmd == "render":
            p.add_argument("output", type=Path)
            p.add_argument("--grid", action="store_true", help="Overlay a normalized coordinate grid")
            p.add_argument("--width", type=int, default=1920)
            p.add_argument("--height", type=int, default=1080)
            p.add_argument("--time", type=float, default=0, help="Animation time in seconds")
    sub.add_parser("mcp", help="Run the local MCP server over stdio")
    if sys.argv[1:] == ["_player"]:
        return player.serve()
    args = parser.parse_args()
    cmd = args.cmd
    try:
        if not cmd:
            from .ui import run

            return run()
        if cmd == "mcp":
            from .agent import serve

            return serve()
        if cmd == "list":
            result = listing()
        elif cmd == "images":
            result = scenes.image_keys()
        elif cmd == "schema":
            result = scenes.SCHEMA
        elif cmd == "show":
            result = scenes.read(args.id)
        elif cmd == "import-image":
            result = {"image": scenes.add_image(args.path)}
        elif cmd == "model":
            result = gltf.import_scene(args.path)
        elif cmd == "objects":
            result = [
                gltf.inspect_model(layer["model"])
                for layer in source(args.source)["layers"]
                if layer["type"] == "world"
            ]
        elif cmd == "photo":
            result = scenes.photo_scene(args.path)
        elif cmd == "toggle":
            result = player.toggle(args.id, args.layer, args.state == "on")
        elif cmd == "validate":
            result = {"valid": True, "name": source(args.source)["name"]}
        elif cmd == "save":
            result = {"id": scenes.save(source(args.source), args.replace)}
        elif cmd == "render":
            check_dimensions(args.width, args.height, args.time)
            from .render import Renderer, load_font

            load_font()
            Renderer(source(args.source), args.width, args.height).png(args.output, args.time, args.grid)
            result = {"file": str(args.output.resolve())}
        else:
            result = player.control(cmd, getattr(args, "id", None), getattr(args, "monitor", None))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)


def check_dimensions(width, height, seconds):
    if not (1 <= width <= 8192 and 1 <= height <= 8192 and width * height <= 34_000_000):
        raise ValueError("Use dimensions from 1 to 8192 and at most 34 megapixels.")
    if not 0 <= seconds <= 86400:
        raise ValueError("Time must be between 0 and 86400 seconds.")


def listing():
    return [
        {"id": key, "name": scene["name"], "motion": scenes.motion(scene)}
        for key, scene in scenes.library().items()
    ]
