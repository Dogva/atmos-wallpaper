"""Explorer wallpaper player. Named pipes carry bounded JSON, never pickles."""

import ctypes
import hashlib
import json
import math
import queue
import subprocess
import sys
import threading
import time
from ctypes.wintypes import HWND, RECT
from functools import cache
from multiprocessing.connection import Client, Listener

import cairo

from . import playback, scenes

PIPE = r"\\.\pipe\Atmos-" + hashlib.sha256(str(scenes.HOME).casefold().encode()).hexdigest()[:24]
STOPPED = {"state": "stopped", "id": None}


class Display(ctypes.Structure):
    _fields_ = [
        ("rect", RECT),
        ("number", ctypes.c_int),
        ("primary", ctypes.c_int),
        ("device", ctypes.c_wchar * 128),
    ]

    @property
    def geometry(self):
        r = self.rect
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def info(self):
        x, y, w, h = self.geometry
        return {
            "number": self.number,
            "primary": bool(self.primary),
            "x": x,
            "y": y,
            "width": w,
            "height": h,
        }


@cache
def native():
    desktop = ctypes.CDLL(str(scenes.ROOT / "runtime/bin/atmos-desktop.dll"))
    desktop.tray_main.argtypes = (ctypes.c_wchar_p,)
    desktop.tray_stop.restype = None
    desktop.mark_editor.restype = None
    desktop.displays.argtypes = (ctypes.POINTER(Display), ctypes.c_int)
    desktop.identify_display.argtypes = (ctypes.POINTER(RECT), ctypes.c_int)
    desktop.identify_display.restype = None
    desktop.attach.argtypes = (ctypes.POINTER(RECT),)
    desktop.attach.restype = HWND
    desktop.detach.argtypes = (HWND,)
    desktop.detach.restype = None
    desktop.alive.argtypes = (HWND,)
    if hasattr(desktop, "check_desktop"):
        desktop.check_desktop.argtypes = (HWND, ctypes.POINTER(RECT))
    else:
        desktop.check_desktop = lambda hwnd, rect: desktop.alive(hwnd)
    desktop.covered.argtypes = (HWND, ctypes.POINTER(RECT))
    if hasattr(desktop, "desktop_visibility"):
        desktop.desktop_visibility.argtypes = (HWND, ctypes.POINTER(RECT))
    else:
        # Older portable builds only detect a covering foreground window.
        desktop.desktop_visibility = lambda hwnd, rect: playback.COVERED * desktop.covered(hwnd, rect)
    if not hasattr(desktop, "display_suspended"):
        desktop.display_suspended = lambda: False
    if not hasattr(desktop, "on_battery"):
        desktop.on_battery = lambda: False
    if hasattr(desktop, "wait_for_work"):
        desktop.wake_player.argtypes = (ctypes.c_int,)
        desktop.wait_for_work.argtypes = (ctypes.c_longlong,)
        desktop.wait_for_work.restype = None
        desktop.watch_desktop.restype = desktop.unwatch_desktop.restype = desktop.wake_player.restype = None
    desktop.present.argtypes = (HWND, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
    if hasattr(desktop, "present_scaled"):
        desktop.present_scaled.argtypes = (*desktop.present.argtypes, ctypes.POINTER(ctypes.c_int))
    return desktop


def displays():
    buf = (Display * 32)()
    found = buf[: native().displays(buf, len(buf))]
    numbers, devices = set(), set()
    for display in found:
        if display.number < 1 or display.number in numbers:
            display.number = next(i for i in range(1, 33) if i not in numbers)
        if display.device in devices:
            display.device = f"DISPLAY{display.number}"
        numbers.add(display.number)
        devices.add(display.device)
    return sorted(found, key=lambda d: d.number)


def identify():
    for display in displays():
        native().identify_display(display.rect, display.number)


def stopped():
    return {**STOPPED, "monitors": [{**d.info(), **STOPPED} for d in displays()]}


def control(command="status", key=None, monitor=None):
    if command == "apply":
        scenes.read(key)
    try:
        conn = Client(PIPE, "AF_PIPE")
    except FileNotFoundError:
        if command != "apply":
            return stopped()
        scenes.HOME.mkdir(parents=True, exist_ok=True)
        with (scenes.HOME / "player.log").open("w", encoding="utf-8") as log:
            child = subprocess.Popen(
                [sys.executable, "-I", "-X", "utf8", "-B", str(scenes.ROOT / "atmos"), "_player"],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        for _ in range(160):
            time.sleep(0.05)
            try:
                conn = Client(PIPE, "AF_PIPE")
                break
            except FileNotFoundError:
                if child.poll() is not None:
                    raise ValueError(f"Player failed to start. See {log.name}.") from None
        else:
            raise ValueError(f"Player startup timed out. See {log.name}.")
    with conn:
        request = [command, key]
        if monitor is not None or command in ("apply", "refresh", "remove"):
            # An older two-field player must reject these commands rather
            # than applying a targeted change to all monitors.
            request.append(monitor)
        conn.send_bytes(json.dumps(request).encode())
        if not conn.poll(12):
            raise ValueError("The desktop player did not respond.")
        try:
            response = json.loads(conn.recv_bytes(32768))
        except EOFError as exc:
            raise ValueError("The player closed unexpectedly. Check player.log.") from exc
        if "unpack" in response.get("error", ""):
            raise ValueError("Stop the older Atmos player in Desktop before changing wallpapers.")
        if "error" in response:
            raise ValueError(response["error"])
        return response


def receive(listener, messages):
    while True:
        try:
            conn = listener.accept()
        except OSError:
            return
        try:
            if conn.poll(2):
                messages.put((conn, conn.recv_bytes(4096)))
                if hasattr(native(), "wait_for_work"):
                    native().wake_player(0)
            else:
                conn.close()
        except (EOFError, OSError):
            conn.close()


class Output:
    """One simulation, clock and child window per assigned monitor."""

    def __init__(self, display, key, scene, previous=None, low_impact=False):
        from .player import render_size
        from .render import Renderer

        self.display = display
        self.key = key
        self.motion = scenes.motion(scene)
        self.paused = bool(previous and previous.paused)
        self.hidden = False
        self.fps = None
        self.elapsed = previous.elapsed if previous else 0
        self.next_frame = 0
        self.window = None
        self.retry_at = 0
        _, _, width, height = display.geometry
        self.dest = None
        if low_impact and self.motion == "animated" and hasattr(native(), "present_scaled"):
            size = render_size(width, height, True, scene.get("aspect"))
            if size != (width, height):
                self.dest = (ctypes.c_int * 4)(0, 0, width, height)
                width, height = size
        self.renderer = Renderer(scene, width, height, previous=previous.renderer if previous else None)
        self.frame = self.renderer.desktop_frame(self.elapsed)
        if self.motion == "clock":
            self.next_frame = time.monotonic() + playback.until_minute()

    def attach(self):
        self.window = native().attach(self.display.rect)
        if not self.window:
            raise ValueError(
                "Windows Explorer's wallpaper layer is unavailable. "
                "Start Explorer or export a PNG from the library."
            )
        self.present()

    def present(self):
        if not self.window:
            return
        self.frame.flush()
        data = ctypes.c_ubyte.from_buffer(self.frame.get_data())
        args = self.window, self.frame.get_width(), self.frame.get_height(), ctypes.byref(data)
        ok = native().present(*args) if self.dest is None else native().present_scaled(*args, self.dest)
        if not ok:
            self.close()

    def check_host(self, now, verify):
        # Keep the simulation and the last frame while Explorer rebuilds its
        # windows. A lost desktop host doesn't mean a disconnected monitor.
        if verify and self.window and not native().check_desktop(self.window, self.display.rect):
            self.close()
        if not self.window and now >= self.retry_at:
            self.window = native().attach(self.display.rect)
            self.retry_at = 0 if self.window else now + 2
            self.hidden = True
            self.fps = None

    def close(self):
        if self.window:
            native().detach(self.window)
            self.window = None

    def status(self):
        state = "paused" if self.paused else "hidden" if self.hidden else "playing"
        return {"state": state, "id": self.key, "motion": self.motion}

    def tick(self, now, delta, fps, repaint):
        if self.fps is None and self.motion == "animated" and fps:
            # The initial frame was already rendered and presented during attach.
            self.next_frame = now + 1 / fps
            delta = 0
        elif self.fps is not None and self.fps != fps:
            self.next_frame = 0
        self.fps = fps
        if self.hidden and fps:
            # Skip time spent asleep and restore even a still or paused frame.
            delta = 0
            repaint = True
        self.hidden = not fps
        if self.hidden:
            return
        if not self.paused:
            self.elapsed += delta
            if self.motion != "still" and now >= self.next_frame:
                self.frame = self.renderer.desktop_frame(self.elapsed, self.frame)
                if self.motion == "clock":
                    self.next_frame = now + playback.until_minute()
                else:
                    self.next_frame = playback.next_frame(now, self.next_frame, fps)
                repaint = True
        if repaint:
            self.present()


class Player:
    def __init__(self):
        self.tray = None
        self.outputs = {}
        self.screens = displays()
        self.default = None
        self.disconnected = {}
        self.check_layout = 0
        self.repaint_after = float("inf")
        self.mount_repaint = float("inf")
        self.prefs = {}
        self.configure()

    def configure(self):
        old_limit = self.prefs.get("low_impact", False)
        self.prefs = scenes.settings()
        low_impact = self.prefs.get("low_impact", False)
        self.battery = low_impact and bool(native().on_battery())
        self.check_power = time.monotonic() + 5
        self.check_coverage = 0
        if old_limit != low_impact:
            for output in list(self.outputs.values()):
                if output.motion == "animated":
                    self.replace([output.display], output.key)

    def replace(self, targets, key, refresh=False):
        # Stage the scene before changing any live assignment. Reuse the window
        # for an existing monitor to avoid flickering on scene edits.
        if not targets:
            return
        scene = scenes.read(key)
        replacements = {}
        try:
            for display in targets:
                old = self.outputs.get(display.device)
                previous = old if refresh or old and key == old.key else None
                new = Output(display, key, scene, previous, self.prefs.get("low_impact", False))
                replacements[display.device] = new
                if not old:
                    new.attach()
        except Exception:
            for new in replacements.values():
                new.close()
            raise
        for device, new in replacements.items():
            if old := self.outputs.get(device):
                new.window, old.window = old.window, None
                new.present()
        self.outputs.update(replacements)
        # A shell transition can finish after the initial WM_PAINT without
        # invalidating our child again. Re-submit the cached pixels once.
        self.mount_repaint = time.monotonic() + 2
        self.check_coverage = 0

    def sync(self):
        # Match by the Windows monitor device path, never enumeration order.
        screens = displays()
        if not screens:
            return
        self.screens = screens
        connected = {d.device: d for d in screens}
        for device, output in list(self.outputs.items()):
            display = connected.get(device)
            if display and output.display.geometry == display.geometry:
                output.display = display
                continue
            self.disconnected[device] = (output.key, output.paused)
            self.outputs.pop(device).close()
        for display in screens:
            if display.device in self.outputs:
                continue
            key, paused = self.disconnected.get(display.device, (self.default, False))
            if key:
                try:
                    self.replace([display], key)
                    self.outputs[display.device].paused = paused
                    self.disconnected.pop(display.device, None)
                except (OSError, ValueError, cairo.Error) as exc:
                    print(f"Monitor {display.number}: {exc}", flush=True)

    def status(self):
        rows = []
        for display in self.screens:
            output = self.outputs.get(display.device)
            rows.append({**display.info(), **(output.status() if output else STOPPED)})
        if not self.outputs:
            return {**STOPPED, "monitors": rows}
        ids = {o.key for o in self.outputs.values()}
        states = {o.status()["state"] for o in self.outputs.values()}
        motions = {o.motion for o in self.outputs.values()}
        return {
            "id": next(iter(ids)) if len(ids) == 1 else None,
            "state": "playing" if "playing" in states else "hidden" if "hidden" in states else "paused",
            "motion": "animated" if "animated" in motions else "clock" if "clock" in motions else "still",
            "fps": scenes.frame_limit(self.prefs, self.battery),
            "monitors": rows,
        }

    def request(self, raw):
        action, key, *optional = json.loads(raw)
        monitor = optional[0] if optional else None
        if action in ("apply", "stop", "pause", "resume"):
            self.sync()
        targets = [d for d in self.screens if monitor is None or d.number == monitor]
        if not targets:
            raise ValueError("Monitor unavailable. Check the monitor numbers in status.")
        if action == "apply":
            self.replace(targets, key)
            if monitor is None:
                self.default = key
                self.disconnected.clear()
        elif action in ("refresh", "remove"):
            # Automatic edits and deletes must never redirect a different scene.
            old, new = key
            targets = [d for d in targets if d.device in self.outputs and self.outputs[d.device].key == old]
            if new:
                self.replace(targets, new, refresh=True)
            else:
                for d in targets:
                    self.outputs.pop(d.device).close()
            if self.default == old:
                self.default = new
            for device, (saved, paused) in self.disconnected.items():
                if saved == old:
                    self.disconnected[device] = (new, paused)
        elif action in ("pause", "resume"):
            self.check_coverage = 0
            for d in targets:
                if output := self.outputs.get(d.device):
                    output.paused = action == "pause"
                    output.next_frame = 0
        elif action == "configure":
            self.configure()
        elif action == "stop":
            for d in targets:
                if output := self.outputs.pop(d.device, None):
                    output.close()
                self.disconnected[d.device] = (None, False)
            if monitor is None:
                self.default = None
                self.disconnected.clear()
        return self.status()

    def tray_event(self):
        if not self.tray:
            # Run the blocking tray menu on its own thread so scenes keep moving.
            self.tray = threading.Thread(
                target=native().tray_main,
                args=(str(scenes.ROOT / "Atmos.exe"),),
                name="notification icon",
                daemon=True,
            )
            self.tray.start()
        choice = native().tray_command(int(all(o.paused for o in self.outputs.values())))
        if choice in (2, 3):
            self.check_coverage = 0
            for output in self.outputs.values():
                output.paused = choice == 2
                output.next_frame = 0
        return choice == 4

    def run(self, messages):
        wait = getattr(native(), "wait_for_work", None)
        last = None
        asleep = False
        while True:
            now = time.monotonic()
            timeout = 10
            moving = False
            if self.outputs:
                if self.tray_event():
                    return
                event = native().pump()
                sleeping = bool(native().display_suspended())
                layout = event & 2 or now >= self.check_layout or (asleep and not sleeping)
                if layout:
                    self.sync()
                    self.check_layout = now + (30 if wait else 2)
                # Explorer can repaint its background just after a child is
                # mounted. Re-present the cached frames once the layout settles,
                # including stills and manually paused scenes.
                repaint = bool(event & 3) or now >= self.repaint_after
                if now >= self.mount_repaint:
                    repaint = True
                    self.mount_repaint = float("inf")
                if event & 3:
                    self.repaint_after = now + 0.35
                elif repaint:
                    self.repaint_after = float("inf")
                verify = bool(layout or event & (4 | 8)) or asleep != sleeping
                check = event or asleep != sleeping or now >= self.check_coverage
                asleep = sleeping
                if check:
                    self.check_coverage = now + (0.5 if wait else 0.25)
                wake = min(self.check_layout, self.mount_repaint, self.repaint_after)
                if not wait:
                    wake = min(wake, self.check_coverage)
                if self.prefs.get("low_impact") and not asleep and now >= self.check_power:
                    self.battery = bool(native().on_battery())
                    self.check_power = now + 5
                    check = True
                watch_coverage = self.prefs["auto_pause"] and not asleep
                for device, output in list(self.outputs.items()):
                    output.check_host(now, verify)
                    if not output.window:
                        output.hidden = True
                        wake = min(wake, output.retry_at)
                        continue
                    fps = output.fps
                    if check or fps is None:
                        visibility = playback.CLEAR
                        if watch_coverage:
                            visibility = native().desktop_visibility(output.window, output.display.rect)
                        fps = scenes.frame_limit(self.prefs, self.battery, visibility=visibility, asleep=asleep)
                    try:
                        output.tick(now, now - last if last is not None else 0, fps, repaint)
                    except (OSError, ValueError, cairo.Error) as exc:
                        print(f"Monitor {output.display.number} stopped: {exc}", flush=True)
                        self.outputs.pop(device).close()
                        self.disconnected[device] = (None, False)
                        continue
                    if not output.paused and not output.hidden and output.motion != "still":
                        wake = min(wake, output.next_frame)
                        moving |= output.motion == "animated"
                    # A resize can change coverage without changing the foreground window.
                    if watch_coverage and not output.paused and output.motion == "animated":
                        wake = min(wake, self.check_coverage)
                if not self.outputs:
                    return
                timeout = max(0, wake - time.monotonic())
            last = now if moving else None
            try:
                if wait and self.outputs:
                    if timeout and messages.empty():
                        wait(math.ceil(timeout * 1_000_000))
                    conn, raw = messages.get_nowait()
                else:
                    conn, raw = messages.get(timeout=timeout)
            except queue.Empty:
                if not self.outputs:
                    return
                continue
            with conn:
                try:
                    result = self.request(raw)
                except (TypeError, ValueError, OSError, cairo.Error) as exc:
                    result = {"error": str(exc)[:1000]}
                try:
                    conn.send_bytes(json.dumps(result, ensure_ascii=False).encode())
                except OSError:
                    pass
            if not self.outputs:
                return


def serve():
    from .render import load_font

    load_font()
    player = Player()
    messages = queue.Queue()
    with Listener(PIPE, "AF_PIPE") as listener:
        watching = hasattr(native(), "wait_for_work")
        if watching:
            native().watch_desktop()
        try:
            threading.Thread(target=receive, args=(listener, messages), daemon=True).start()
            player.run(messages)
        finally:
            if watching:
                native().unwatch_desktop()
            for output in player.outputs.values():
                output.close()
            if player.tray:
                native().tray_stop()
                player.tray.join(timeout=1)
