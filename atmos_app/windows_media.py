"""Use the portable GTK codecs and a small native noise renderer on Windows."""

import ctypes as c
from functools import lru_cache

import cairo
import gi

from .scenes import ROOT

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

BIN = ROOT / "runtime/bin"


def image_png(path):
    from gi.repository import GLib

    kind, width, height = GdkPixbuf.Pixbuf.get_file_info(str(path))
    if kind and kind.get_name() in ("jpeg", "png"):
        if width * height > 36_000_000:
            raise ValueError("Please use an image under 36 megapixels.")
        try:
            picture = GdkPixbuf.Pixbuf.new_from_file(str(path)).apply_embedded_orientation()
        except GLib.Error as exc:
            raise ValueError(str(exc)) from exc
    else:
        data = path.read_bytes()
        decoder = c.CDLL(str(BIN / "libwebpdecoder-3.dll"))
        x, y = c.c_int(), c.c_int()
        if not decoder.WebPGetInfo(data, c.c_size_t(len(data)), c.byref(x), c.byref(y)):
            raise ValueError("Please choose a PNG, JPEG or WebP image.")
        if x.value * y.value > 36_000_000:
            raise ValueError("Please use an image under 36 megapixels.")
        rgba = c.create_string_buffer(4 * x.value * y.value)
        decode = decoder.WebPDecodeRGBAInto
        decode.restype = c.c_void_p
        if not decode(data, c.c_size_t(len(data)), rgba, c.c_size_t(len(rgba)), x.value * 4):
            raise ValueError("Could not decode the WebP image.")
        picture = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(rgba.raw), GdkPixbuf.Colorspace.RGB, True, 8, x.value, y.value, x.value * 4
        )
    return picture.save_to_bufferv("png", ["compression"], ["2"])[1]


@lru_cache(maxsize=2)
def jpeg(path):
    # Starter art is opaque. Copy straight to Cairo without a PNG round trip.
    from gi.repository import GLib

    try:
        image = GdkPixbuf.Pixbuf.new_from_file(str(path))
    except GLib.Error as exc:
        raise ValueError(str(exc)) from exc
    width, height = image.get_width(), image.get_height()
    if image.get_n_channels() != 3:
        raise ValueError("Expected RGB artwork")
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    data = surface.get_data()
    pixels = memoryview(image.get_pixels())
    stride = image.get_rowstride()
    # Account for Pixbuf row padding and Cairo's little-endian BGRX order.
    for y in range(height):
        row = pixels[y * stride : y * stride + width * 3]
        start = y * surface.get_stride()
        out = data[start : start + width * 4]
        for i in range(3):
            out[2 - i :: 4] = row[i::3]
    surface.mark_dirty()
    return surface


@lru_cache(maxsize=4)
def field(seed):
    lib = c.CDLL(str(BIN / "atmos-sky.dll"))
    grid = (c.c_float * (512 * 1024))()
    lib.noise_map(grid, (c.c_float * (256 * 512))(), seed)
    return lib, grid


def clouds(seed, width, height, params):
    lib, grid = field(seed)
    pixels = bytearray(width * height * 4)
    lib.sky(
        grid,
        (c.c_float * (width * (height + 4)))(),
        (c.c_ubyte * len(pixels)).from_buffer(pixels),
        width,
        height,
        (c.c_double * 10)(*params),
    )
    return cairo.ImageSurface.create_for_data(pixels, cairo.FORMAT_ARGB32, width, height)
