"""Local player client. Import GTK only in the dedicated wallpaper process."""

import hashlib
import json
import os
import socket
import subprocess
import time
from pathlib import Path

from . import gltf, scenes


def endpoint():
    key = f"{scenes.HOME}:{os.getenv('DISPLAY')}"
    folder = Path(os.getenv("XDG_RUNTIME_DIR") or scenes.HOME) / "atmos"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return str(folder / (hashlib.sha256(key.encode()).hexdigest()[:16] + ".sock"))


def control(command="status", key=None, monitor=None):
    if os.name == "nt":
        from .windows_player import control as windows_control

        return windows_control(command, key, monitor)

    if monitor is not None:
        raise ValueError("Per-monitor playback is available in the Windows version.")

    if command == "apply":
        scenes.read(key)
        if os.getenv("XDG_SESSION_TYPE") == "wayland" or not os.getenv("DISPLAY"):
            raise ValueError("Live playback needs an X11 desktop. Use Export PNG on Wayland.")
    path = endpoint()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.bind("")  # Automatic, unique Linux reply address.
        client.settimeout(5)
        message = json.dumps([command, key]).encode()
        try:
            client.sendto(message, path)
        except (FileNotFoundError, ConnectionRefusedError):
            if command != "apply":
                return {"state": "stopped", "id": None}
            scenes.HOME.mkdir(exist_ok=True, parents=True)
            with (scenes.HOME / "player.log").open("w") as log:
                child = subprocess.Popen(
                    [str(scenes.ROOT / "atmos"), "_player"],
                    env={**os.environ, "GDK_BACKEND": "x11"},
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=log,
                )
            for _ in range(100):
                time.sleep(0.03)
                try:
                    client.sendto(message, path)
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    if child.poll() is not None:
                        raise ValueError(f"Player failed to start. See {log.name}.") from None
            else:
                raise ValueError(f"Player startup timed out. See {log.name}.")
        result = json.loads(client.recv(4096))
        if "error" in result:
            raise ValueError(result["error"])
        return result


def serve():
    if os.name == "nt":
        from .windows_player import serve as windows_serve

        return windows_serve()

    import fcntl

    path = endpoint()
    with open(path + ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        run_desktop(path)


def run_desktop(path):
    import signal

    import cairo
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("Wnck", "3.0")
    from gi.repository import Gdk, GLib, Gtk, Wnck

    from .render import Renderer, load_font

    load_font()
    Path(path).unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    server.bind(path)
    display = Gdk.Display.get_default()
    screen = Wnck.Screen.get_default()
    screen.force_update()

    class Desktop:
        def __init__(self, monitor, scene):
            geometry = monitor.get_geometry()
            self.renderer = Renderer(scene, geometry.width, geometry.height)
            window = self.window = Gtk.Window()
            window.set_title("Atmos wallpaper")
            # Mutter stacks BELOW windows above desktop icons. Use the desktop
            # layer alone and lower within it after mapping the window.
            window.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
            window.set_accept_focus(False)
            window.set_focus_on_map(False)
            window.set_skip_pager_hint(True)
            window.set_skip_taskbar_hint(True)
            window.set_decorated(False)
            window.set_app_paintable(True)
            window.stick()
            window.set_default_size(geometry.width, geometry.height)
            window.move(geometry.x, geometry.y)
            window.connect("draw", self.draw)
            window.realize()
            window.get_window().input_shape_combine_region(cairo.Region(), 0, 0)
            window.get_window().set_pass_through(True)
            window.show()
            window.get_window().lower()

        def draw(self, _, ctx):
            try:
                self.renderer.draw(ctx, elapsed())
            except (ValueError, OSError, cairo.Error) as exc:
                print(f"Scene stopped: {exc}", flush=True)
                Gtk.main_quit()
            return True

    desktops = []
    current = None
    prefs = scenes.settings()
    timer = None
    rate = "still"
    paused = covered = False
    started = time.monotonic()
    frozen = None

    def elapsed():
        return (frozen if frozen is not None else time.monotonic()) - started

    def redraw():
        for desktop in desktops:
            desktop.window.queue_draw()
        return True

    def schedule():
        nonlocal timer, frozen, started
        if timer:
            GLib.source_remove(timer)
            timer = None
        if paused or covered:
            if frozen is None:
                frozen = time.monotonic()
            return
        if frozen is not None:
            started += time.monotonic() - frozen
            frozen = None
        redraw()
        if rate == "animated":
            timer = GLib.timeout_add(round(1000 / prefs["fps"]), redraw)
        elif rate == "clock":
            timer = GLib.timeout_add_seconds(1, redraw)

    def visibility(*_):
        nonlocal covered
        active = screen.get_active_window()
        hidden = bool(prefs["auto_pause"] and active and (active.is_fullscreen() or active.is_maximized()))
        if hidden != covered:
            covered = hidden
            schedule()
        return True

    def apply(key):
        nonlocal current, desktops, started, paused, frozen, rate, prefs
        scene = scenes.read(key)
        new = [Desktop(display.get_monitor(i), scene) for i in range(display.get_n_monitors())]
        for old in desktops:
            old.window.destroy()
        desktops = new
        if key != current:
            started, paused, frozen = time.monotonic(), False, None
        current = key
        rate = scenes.motion(scene)
        prefs = scenes.settings()
        visibility()
        schedule()

    def message(*_):
        nonlocal paused, prefs
        raw, address = server.recvfrom(4096)
        try:
            command, key = json.loads(raw)
            if command == "apply":
                apply(key)
            elif command in ("pause", "resume"):
                paused = command == "pause"
                schedule()
            elif command == "configure":
                prefs = scenes.settings()
                visibility()
                schedule()
            elif command == "stop":
                Gtk.main_quit()
            state = "paused" if paused else "hidden" if covered else "playing"
            result = (
                {"state": "stopped", "id": None}
                if command == "stop"
                else {"state": state, "id": current, "fps": prefs["fps"], "motion": rate}
            )
        except (OSError, ValueError, cairo.Error, GLib.Error, TypeError) as exc:
            result = {"error": str(exc)[:850]}
            if not current:
                Gtk.main_quit()
        try:
            server.sendto(json.dumps(result, ensure_ascii=False).encode(), address)
        except OSError:
            pass  # A client may have closed while the scene was loading.
        return True

    def monitors_changed(*_):
        if current:
            apply(current)

    Gdk.Screen.get_default().connect("monitors-changed", monitors_changed)
    GLib.io_add_watch(server, GLib.PRIORITY_DEFAULT, GLib.IO_IN, message)
    GLib.timeout_add_seconds(1, visibility)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    try:
        Gtk.main()
    finally:
        server.close()
        Path(path).unlink(missing_ok=True)


def active(key):
    status = control()
    return status["id"] == key or any(d["id"] == key for d in status.get("monitors", []))


def update_active(key, replacement):
    """Only refresh or stop the outputs that currently use this scene."""
    if os.name == "nt":
        return control("refresh" if replacement else "remove", [key, replacement])
    if active(key):
        return control("apply", replacement) if replacement else control("stop")


def toggle(key, selector, visible):
    scene = scenes.read(key)
    candidates = [
        layer
        for i, layer in enumerate(scene["layers"])
        if selector.casefold() in (str(i), layer["type"], layer.get("label", "").casefold())
    ]
    effect = selector.casefold().removeprefix("world.")
    worlds = [layer for layer in scene["layers"] if layer["type"] == "world" and effect in gltf.EFFECTS]
    field = selector.casefold().removeprefix("landscape.")
    landscapes = [
        layer
        for layer in scene["layers"]
        if layer["type"] == "landscape" and field in scenes.LANDSCAPES[layer["image"]]
    ]
    if not selector or not (candidates or worlds or landscapes):
        raise ValueError("No matching layer. Use its type, label or zero-based layer index.")
    for layer in candidates:
        layer["visible"] = visible
    for world in worlds:
        world[effect] = visible
    for layer in landscapes:
        layer[field] = visible
    saved_id = scenes.save(scene, None if key in scenes.STARTERS else key)
    update_active(key, saved_id)
    return {"id": saved_id, "updated": len(candidates) + len(worlds) + len(landscapes), "visible": visible}
