"""Run local Python scene code out of process. Never fall back to a host exec."""

import fcntl
import json
import mmap
import os
import shutil
import socket
import subprocess
from pathlib import Path

import cairo


class Program:
    def __init__(self, width, height, code, seed, photo):
        wrapper = shutil.which("bwrap")
        if not wrapper:
            raise ValueError("Install bubblewrap to run Python scenes.")
        self.last = 0
        self.process = None
        self.socket, worker = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.socket.settimeout(2)
        fd = os.memfd_create("drift", os.MFD_ALLOW_SEALING)
        try:
            os.ftruncate(fd, width * height * 4)
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL)
            self.pixels = mmap.mmap(fd, 0)
            self.surface = cairo.ImageSurface.create_for_data(
                self.pixels, cairo.FORMAT_ARGB32, width, height
            )
            frame = cairo.Context(self.surface)
            frame.set_source_surface(photo)
            frame.paint()
            self.surface.flush()
            command = [
                wrapper,
                "--unshare-all",
                "--die-with-parent",
                "--new-session",
                "--clearenv",
                "--ro-bind",
                "/usr",
                "/usr",
                "--symlink",
                "usr/lib",
                "/lib",
                "--symlink",
                "usr/lib64",
                "/lib64",
                "--ro-bind",
                "/etc/fonts",
                "/etc/fonts",
                "--ro-bind",
                str(Path(__file__).with_name("worker.py")),
                "/worker.py",
                "--dev",
                "/dev",
                "--tmpfs",
                "/tmp",
                "--cap-drop",
                "ALL",
                "/usr/bin/python3",
                "-I",
                "/worker.py",
                str(worker.fileno()),
                str(fd),
            ]
            self.process = subprocess.Popen(
                command,
                pass_fds=(worker.fileno(), fd),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            worker.close()
            os.close(fd)
        self.request([width, height, seed, code])
        self.socket.settimeout(0.35)

    def request(self, data):
        try:
            self.socket.send(json.dumps(data, ensure_ascii=False).encode())
            reply = self.socket.recv(2048)
        except OSError as exc:
            self.close()
            raise ValueError(f"Scene worker failed or timed out. Check bubblewrap. {exc}") from exc
        if reply != b"ok":
            self.close()
            raise ValueError(reply.decode(errors="replace") or "Could not start the isolated scene worker.")

    def draw(self, ctx, t, wind, alpha):
        # Advance physics at 60 Hz, independent of the configured render cap.
        target = int(t * 60)
        steps = min(600 if not self.last else 30, max(0, target - self.last))
        self.last = target
        self.request([wind.velocity(i / 60) for i in range(target - steps, target)])
        self.surface.mark_dirty()
        ctx.set_source_surface(self.surface)
        ctx.paint_with_alpha(alpha)

    def close(self):
        if hasattr(self, "socket"):
            self.socket.close()
        if getattr(self, "process", None) is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
            self.process = None

    def __del__(self):
        self.close()
