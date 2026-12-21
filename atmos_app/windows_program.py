"""Windows custom programs require explicit, per-source approval in Studio.

The worker has the user's permissions. It is separate for responsiveness, not
a security boundary. Neither the MCP server nor imported JSON can grant trust.
"""

import hashlib
import json
import mmap
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import cairo

from . import scenes


def approval(code):
    digest = hashlib.sha256(code.encode()).hexdigest()
    return scenes.HOME / "trusted" / digest


def trusted(code):
    return code == scenes.STARTERS["koi-pond"]["layers"][0]["code"] or approval(code).is_file()


def approve(code):
    record = approval(code)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.touch()


def read_replies(stream, inbox):
    try:
        while line := stream.readline(16384):
            inbox.put(line)
    finally:
        inbox.put(None)


class Program:
    process = None

    def __init__(self, width, height, code, seed, photo):
        if not trusted(code):
            raise ValueError("Review this program in Studio → Edit Python → Update preview to approve it.")
        self.last = 0
        name = "Atmos-" + uuid.uuid4().hex
        size = width * height * 4
        self.pixels = mmap.mmap(-1, size, tagname=name)
        self.surface = cairo.ImageSurface.create_for_data(self.pixels, cairo.FORMAT_ARGB32, width, height)
        frame = cairo.Context(self.surface)
        frame.set_source_surface(photo)
        frame.paint()
        self.surface.flush()
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-X",
                "utf8",
                "-B",
                str(Path(__file__).with_name("worker.py")),
                name,
                str(size),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.inbox = queue.Queue()
        threading.Thread(target=read_replies, args=(self.process.stdout, self.inbox), daemon=True).start()
        self.request([width, height, seed, code], 6)

    def request(self, data, timeout=1):
        try:
            self.process.stdin.write(json.dumps(data).encode() + b"\n")
            self.process.stdin.flush()
            line = self.inbox.get(timeout=timeout)
            if not line:
                raise ValueError("The program closed unexpectedly.")
            result = json.loads(line)
            if result != "ok":
                raise ValueError(result)
        except (queue.Empty, OSError, ValueError) as exc:
            self.close()
            raise ValueError(str(exc) or "Scene worker timed out.") from exc

    def draw(self, ctx, t, wind, alpha):
        target = int(t * 60)
        steps = min(600 if not self.last else 30, max(0, target - self.last))
        self.last = target
        self.request([wind.velocity(i / 60) for i in range(target - steps, target)])
        self.surface.mark_dirty()
        ctx.set_source_surface(self.surface)
        ctx.paint_with_alpha(alpha)

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None

    def __del__(self):
        self.close()
