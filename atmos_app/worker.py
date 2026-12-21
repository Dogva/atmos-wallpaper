"""Linux uses bubblewrap. Windows requires trusted source before launch."""

import json
import mmap
import os
import random
import sys
import traceback

import cairo

if os.name == "nt":

    class Channel:
        def __init__(self):
            self.out = sys.stdout.buffer
            sys.stdout = sys.stderr

        def recv(self, size):
            return sys.stdin.buffer.readline()

        def send(self, data):
            self.out.write(json.dumps(data.decode(errors="replace")).encode() + b"\n")
            self.out.flush()

    channel = Channel()
    pixels = mmap.mmap(-1, int(sys.argv[2]), tagname=sys.argv[1])
else:
    import resource
    import socket

    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (48, 48))
    resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))
    channel = socket.socket(fileno=int(sys.argv[1]))
    pixels = mmap.mmap(int(sys.argv[2]), 0)
try:
    width, height, seed, code = json.loads(channel.recv(150000))
    frame = cairo.ImageSurface.create_for_data(pixels, cairo.FORMAT_ARGB32, width, height)
    photo = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    original = cairo.Context(photo)
    original.set_source_surface(frame)
    original.paint()
    env = {
        "photo": photo,
        "W": width,
        "H": height,
        "rng": random.Random(seed),
        "cairo": cairo,
        "__name__": "scene",
    }
    # Only approved code reaches this point on Windows.
    exec(compile(code, "<wallpaper>", "exec"), env)  # noqa: S102
    update, draw = env["update"], env["draw"]
    channel.send(b"ok")
    while request := channel.recv(32768):
        gusts = json.loads(request)
        for wind in gusts:
            update(1 / 60, wind)
        ctx = cairo.Context(frame)
        ctx.set_operator(cairo.OPERATOR_CLEAR)
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)
        draw(ctx)
        frame.flush()
        channel.send(b"ok")
except BaseException:  # noqa: BLE001 - include script exits in the error sent to Studio
    channel.send(traceback.format_exc(limit=4).encode()[-2000:])
