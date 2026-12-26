"""Local player client. Import GTK only in the dedicated wallpaper process."""

import hashlib
import json
import os
import socket
import subprocess
import time
from pathlib import Path

from . import gltf, playback, scenes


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
        try:
            os.nice(5)
        except OSError:
            pass
        run_desktop(path)


def on_battery(supplies=Path("/sys/class/power_supply")):
    for supply in supplies.glob("*"):
        try:
            if (supply / "type").read_text().strip() != "Battery":
                continue
            scope = supply / "scope"
            if scope.is_file() and scope.read_text().strip() == "Device":
                continue
            if (supply / "status").read_text().strip() == "Discharging":
                return True
        except OSError:
            continue  # Power supplies can disappear during a dock change.
    return False


def render_size(width, height, low_impact, aspect=None):
    # Renderer fills the screen before cropping. Count the offscreen margins
    # too, particularly for landscape wallpapers on portrait displays.
    aspect = aspect or width / height
    pixels = max(width, height * aspect) * max(height, width / aspect)
    if not low_impact or pixels <= 1920 * 1080:
        return width, height
    scale = (1920 * 1080 / pixels) ** 0.5
    return max(2, round(width * scale)), max(2, round(height * scale))


def desktop_visibility(monitor, windows):
    """Classify a single X11 monitor using windows on the current workspace."""
    x, y, w, h = monitor
    visibility = playback.CLEAR
    for (left, top, width, height), maximized, active in windows:
        right, bottom = left + width, top + height
        if left >= x + w or right <= x or top >= y + h or bottom <= y:
            continue
        if left <= x and top <= y and right >= x + w and bottom >= y + h:
            return playback.COVERED
        if maximized:
            # Ignore borders that extend onto an adjacent monitor.
            if left <= x + w / 2 < right and top <= y + h / 2 < bottom:
                return playback.COVERED
        elif active:
            visibility = playback.PARTIAL
    return visibility


def run_desktop(path):
    import signal

    import cairo
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("Wnck", "3.0")
    from gi.repository import Gdk, Gio, GLib, Gtk, Wnck

    from .render import Renderer, load_font
    from .widgets import FrameClock

    load_font()
    Path(path).unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    server.bind(path)
    display = Gdk.Display.get_default()
    screen = Wnck.Screen.get_default()
    screen.force_update()

    class Desktop:
        def __init__(self, monitor, scene, limit, elapsed):
            geometry = monitor.get_geometry()
            # libwnck uses X11 pixels, GDK exposes logical coordinates.
            scale = monitor.get_scale_factor()
            rect = geometry.x, geometry.y, geometry.width, geometry.height
            self.bounds = tuple(scale * n for n in rect)
            w, h = render_size(geometry.width, geometry.height, limit, scene.get("aspect"))
            self.scale = geometry.width / w, geometry.height / h
            self.renderer = Renderer(scene, w, h)
            window = self.window = Gtk.Window()
            self.clock = FrameClock(window, elapsed)
            self.fps = None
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
            window.connect("destroy", lambda *_: self.clock.stop())
            window.realize()
            window.get_window().input_shape_combine_region(cairo.Region(), 0, 0)
            window.get_window().set_pass_through(True)
            window.show()
            window.get_window().lower()

        def draw(self, _, ctx):
            try:
                ctx.scale(*self.scale)
                self.renderer.draw(ctx, self.clock.elapsed())
            except (ValueError, OSError, cairo.Error) as exc:
                print(f"Scene stopped: {exc}", flush=True)
                Gtk.main_quit()
            return True

    desktops = []
    current = None
    prefs = scenes.settings()
    battery = on_battery()
    power_timer = None
    rate = "still"
    paused = covered = asleep = False

    def schedule():
        nonlocal covered, power_timer, battery
        windows = []
        if prefs["auto_pause"] and not (paused or asleep or screen.get_showing_desktop()):
            workspace = screen.get_active_workspace()
            for win in screen.get_windows():
                if win.get_window_type() not in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG):
                    continue
                if win.is_minimized() or win.is_shaded():
                    continue
                if workspace and not win.is_visible_on_workspace(workspace):
                    continue
                maximized = win.is_maximized() or win.is_fullscreen()
                windows.append((win.get_geometry(), maximized, win.is_active()))
        levels = [desktop_visibility(desktop.bounds, windows) for desktop in desktops]
        watch_power = (
            prefs["low_impact"] and rate == "animated" and not (paused or asleep)
            and any(level != playback.COVERED for level in levels)
        )
        if watch_power and not power_timer:
            battery = on_battery()
            power_timer = GLib.timeout_add_seconds(5, check_power)
        elif not watch_power and power_timer:
            GLib.source_remove(power_timer)
            power_timer = None
        for desktop, visibility in zip(desktops, levels):
            fps = 0 if paused else scenes.frame_limit(
                prefs, battery, visibility=visibility, asleep=asleep
            )
            if desktop.fps != fps:
                desktop.fps = fps
                desktop.clock.start(rate, fps)
        covered = bool(desktops) and all(not desktop.fps for desktop in desktops)

    def check_power():
        nonlocal battery
        now = on_battery()
        if now != battery:
            battery = now
            if prefs["low_impact"] and rate == "animated":
                schedule()
        return True

    # Window-manager events replace the periodic foreground-window poll.
    # Coalesce geometry notifications while dragging or resizing a window.
    pending = None

    def update():
        nonlocal pending
        pending = None
        schedule()
        return False

    def changed(*_):
        nonlocal pending
        if not pending and prefs["auto_pause"] and not (paused or asleep):
            pending = GLib.timeout_add(100, update)

    def watch_window(_, window):
        for signal_name in ("state-changed", "geometry-changed", "workspace-changed"):
            window.connect(signal_name, changed)
        changed()

    def screensaver_changed(_bus, _name, _path, _iface, _signal, params):
        nonlocal asleep
        (asleep,) = params.unpack()
        schedule()

    def apply(key):
        nonlocal current, desktops, paused, rate, prefs
        scene = scenes.read(key)
        settings = scenes.settings()
        limit = settings["low_impact"] and scenes.motion(scene) == "animated"
        new = []
        for i in range(display.get_n_monitors()):
            elapsed = desktops[i].clock.elapsed() if key == current and i < len(desktops) else 0
            new.append(Desktop(display.get_monitor(i), scene, limit, elapsed))
        for old in desktops:
            old.window.destroy()
        desktops = new
        if key != current:
            paused = False
        current = key
        rate = scenes.motion(scene)
        prefs = settings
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
                settings = scenes.settings()
                if current and rate == "animated" and settings["low_impact"] != prefs["low_impact"]:
                    apply(current)
                else:
                    prefs = settings
                    schedule()
            elif command == "stop":
                Gtk.main_quit()
            state = "paused" if paused else "hidden" if covered else "playing"
            battery_status = battery if power_timer else on_battery()
            result = (
                {"state": "stopped", "id": None}
                if command == "stop"
                else {
                    "state": state,
                    "id": current,
                    "fps": scenes.frame_limit(prefs, battery_status),
                    "low_impact": prefs["low_impact"],
                    "on_battery": battery_status,
                    "motion": rate,
                }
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
    screen.connect("window-opened", watch_window)
    for window in screen.get_windows():
        watch_window(screen, window)
    for event in (
        "window-closed", "active-window-changed", "active-workspace-changed", "showing-desktop-changed"
    ):
        screen.connect(event, changed)
    if os.getenv("DBUS_SESSION_BUS_ADDRESS"):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            for service in ("org.gnome.ScreenSaver", "org.freedesktop.ScreenSaver"):
                bus.signal_subscribe(
                    service, service, "ActiveChanged", None, None,
                    Gio.DBusSignalFlags.NONE, screensaver_changed
                )
        except GLib.Error:
            pass  # A session bus isn't required for X11 playback.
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
