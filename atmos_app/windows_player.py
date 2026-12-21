"""Explorer wallpaper player. Named pipes carry bounded JSON, never pickles."""

import ctypes
import hashlib
import json
import queue
import subprocess
import sys
import threading
import time
from ctypes.wintypes import HWND, RECT
from functools import cache
from multiprocessing.connection import Client, Listener

import cairo

from . import scenes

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
    desktop.covered.argtypes = (HWND, ctypes.POINTER(RECT))
    desktop.present.argtypes = (HWND, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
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
            else:
                conn.close()
        except (EOFError, OSError):
            conn.close()


class Output:
    """One simulation, clock and child window per assigned monitor."""

    def __init__(self, display, key, scene, previous=None):
        from .render import Renderer

        self.display = display
        self.key = key
        self.motion = scenes.motion(scene)
        self.paused = bool(previous and previous.paused)
        self.hidden = False
        self.elapsed = previous.elapsed if previous else 0
        self.next_frame = 0
        self.window = None
        _, _, width, height = display.geometry
        self.renderer = Renderer(scene, width, height, previous=previous.renderer if previous else None)
        self.frame = self.renderer.frame(self.elapsed)

    def attach(self):
        self.window = native().attach(self.display.rect)
        if not self.window:
            raise ValueError(
                "Windows Explorer's wallpaper layer is unavailable. "
                "Start Explorer or export a PNG from the library."
            )
        self.present()

    def present(self):
        self.frame.flush()
        data = ctypes.c_ubyte.from_buffer(self.frame.get_data())
        native().present(self.window, self.frame.get_width(), self.frame.get_height(), ctypes.byref(data))

    def close(self):
        if self.window:
            native().detach(self.window)
            self.window = None

    def status(self):
        state = "paused" if self.paused else "hidden" if self.hidden else "playing"
        return {"state": state, "id": self.key, "motion": self.motion}

    def tick(self, now, delta, fps, repaint):
        if not (self.paused or self.hidden):
            self.elapsed += delta
            if now >= self.next_frame:
                self.renderer.draw(cairo.Context(self.frame), self.elapsed)
                delay = {"still": float("inf"), "clock": 1, "animated": 1 / fps}[self.motion]
                self.next_frame = now + delay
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
        self.configure()

    def configure(self):
        self.prefs = scenes.settings()
        self.check_coverage = 0
        for output in self.outputs.values():
            output.next_frame = 0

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
                new = Output(display, key, scene, old if refresh or old and key == old.key else None)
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
            if display and output.display.geometry == display.geometry and native().alive(output.window):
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
            "fps": self.prefs["fps"],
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
            for output in self.outputs.values():
                output.paused = choice == 2
                output.next_frame = 0
        return choice == 4

    def run(self, messages):
        last = time.monotonic()
        while True:
            now = time.monotonic()
            timeout = 0.1
            if self.outputs:
                if self.tray_event():
                    return
                event = native().pump()
                if event == 2 or now >= self.check_layout:
                    self.sync()
                    self.check_layout = now + 2
                # Explorer can repaint its background just after a child is
                # mounted. Re-present the cached frames once the layout settles,
                # including stills and manually paused scenes.
                repaint = bool(event) or now >= self.repaint_after
                if now >= self.mount_repaint:
                    repaint = True
                    self.mount_repaint = float("inf")
                if event:
                    self.repaint_after = now + 0.35
                elif repaint:
                    self.repaint_after = float("inf")
                check = now >= self.check_coverage
                if check:
                    self.check_coverage = now + 0.75
                for device, output in list(self.outputs.items()):
                    if check:
                        output.hidden = bool(
                            self.prefs["auto_pause"]
                            and native().covered(output.window, output.display.rect)
                        )
                    try:
                        output.tick(now, now - last, self.prefs["fps"], repaint)
                    except (OSError, ValueError, cairo.Error) as exc:
                        print(f"Monitor {output.display.number} stopped: {exc}", flush=True)
                        self.outputs.pop(device).close()
                        self.disconnected[device] = (None, False)
                        continue
                    if not output.paused and not output.hidden:
                        timeout = min(timeout, max(0, output.next_frame - time.monotonic()))
                if not self.outputs:
                    return
            last = now
            try:
                conn, raw = messages.get(timeout=timeout if self.outputs else 10)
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
        threading.Thread(target=receive, args=(listener, messages), daemon=True).start()
        try:
            player.run(messages)
        finally:
            for output in player.outputs.values():
                output.close()
            if player.tray:
                native().tray_stop()
                player.tray.join(timeout=1)
