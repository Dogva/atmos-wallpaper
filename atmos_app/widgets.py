"""Shared native controls and preview widgets."""

import math
import time
from functools import lru_cache

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from . import scenes
from .render import Renderer

MINT = "#65eed1"
INK = "#091e1d"
WHITE = "#f5f7fa"
MUTED = "#a6a9b5"


def style(widget, classes):
    for cls in classes.split():
        widget.get_style_context().add_class(cls)
    return widget


def margin(widget, x=0, y=None):
    widget.set_margin_start(x)
    widget.set_margin_end(x)
    widget.set_margin_top(x if y is None else y)
    widget.set_margin_bottom(x if y is None else y)
    return widget


def box(gap=0, vertical=False, cls=""):
    return style(
        Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=gap
        ),
        cls,
    )


def add(parent, *children):
    for child in children:
        if child is None:
            continue
        if isinstance(child, tuple):
            parent.pack_start(child[0], True, True, 0)
        else:
            parent.pack_start(child, False, True, 0)
    return parent


def clear(parent):
    for child in parent.get_children():
        child.destroy()


def label(text, cls="", wrap=False, truncate=False):
    widget = style(Gtk.Label(label=text, xalign=0), cls)
    if truncate:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        widget.set_max_width_chars(1)
    if wrap:
        widget.set_line_wrap(True)
        widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(60)
    return widget


@lru_cache(maxsize=160)
def icon_data(name, color, size, fill=False):
    svg = (scenes.ASSETS / "icons" / (name + ".svg")).read_text().replace("currentColor", color)
    if fill or name in ("pause", "play"):
        svg = svg.replace('fill="none"', f'fill="{color}"')
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.set_size(size, size)
    loader.write(svg.encode())
    loader.close()
    return loader.get_pixbuf()


def icon(name, color=MUTED, size=17, fill=False):
    result = Gtk.Image.new_from_pixbuf(icon_data(name, color, size, fill))
    result.set_valign(Gtk.Align.CENTER)
    return result


def button(text="", symbol=None, action=None, cls="", tip=None, color=None, size=17, fill=False):
    result = style(Gtk.Button(), "control " + cls)
    color = color or (INK if "primary" in cls else MINT if "active" in cls else WHITE)
    if symbol and not text:
        style(result, "square")
    row = box(8)
    row.set_halign(Gtk.Align.CENTER)
    if symbol:
        add(row, icon(symbol, color, size, fill))
    if text:
        add(row, label(text))
    result.add(row)
    if tip:
        result.set_tooltip_text(tip)
    result.get_accessible().set_name(text or tip or symbol)
    if action:
        result.connect("clicked", lambda _: action())
    result.connect(
        "realize",
        lambda b: (
            b.get_window().set_cursor(Gdk.Cursor.new_from_name(b.get_display(), "pointer"))
            if b.get_has_window()
            else None
        ),
    )
    return result


def entry(text="", hint="", cls=""):
    field = style(Gtk.Entry(), cls)
    field.set_placeholder_text(hint)
    field.set_text(text)
    return field


def scroll(content, horizontal=False):
    viewport = Gtk.ScrolledWindow()
    viewport.set_policy(
        Gtk.PolicyType.AUTOMATIC if horizontal else Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC
    )
    viewport.add(content)
    return viewport


def popup(anchor, options):
    pop = Gtk.Popover.new(anchor)
    content = margin(box(3, True), 6)
    pop.add(content)
    for name, symbol, callback in options:

        def select(fn=callback):
            pop.popdown()
            fn()

        control = button(name, symbol, select, "menuitem", size=16)
        control.get_child().set_halign(Gtk.Align.START)
        add(content, control)
    pop.connect("closed", lambda *_: GLib.idle_add(pop.destroy))
    pop.show_all()
    pop.popup()


def overlay(base, child, x, y, pad=0):
    child.set_halign(x)
    child.set_valign(y)
    margin(child, pad)
    base.add_overlay(child)


def rounded(ctx, w, h, r, inset=0):
    ctx.new_sub_path()
    for x, y, a in [(w - r, r, -1), (w - r, h - r, 0), (r, h - r, 1), (r, r, 2)]:
        ctx.arc(x, y, r - inset, a * math.pi / 2, (a + 1) * math.pi / 2)
    ctx.close_path()


class Preview(Gtk.DrawingArea):
    def __init__(self, scene, mode="studio", fps=24, selected=False):
        super().__init__()
        self.mode, self.fps, self.selected = mode, fps, selected
        self.renderer = self.size = self.timer = self.error = None
        self.paused = False
        self.started = time.monotonic()
        self.frozen = 0
        self.scene = scene
        self.points = None
        self.connect("map", lambda *_: self.schedule())
        self.connect("unmap", lambda *_: self.cancel())
        self.connect("destroy", self.cleanup)
        self.connect("draw", self.draw_scene)

    def cleanup(self, *_):
        self.cancel()
        self.renderer = None

    def cancel(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None

    def schedule(self):
        self.cancel()
        rate = scenes.motion(self.scene)
        if self.paused or self.mode == "tile" or rate == "still" or not self.get_mapped():
            return
        delay = 1000 if rate == "clock" else round(1000 / self.fps)
        self.timer = GLib.timeout_add(delay, self.tick)

    def tick(self):
        self.queue_draw()
        return True

    def elapsed(self):
        return self.frozen if self.paused else time.monotonic() - self.started

    def toggle(self):
        if self.paused:
            self.started = time.monotonic() - self.frozen
        else:
            self.frozen = self.elapsed()
        self.paused = not self.paused
        self.schedule()
        self.queue_draw()

    def refresh(self):
        self.size = self.error = None
        # Keep a single environment alive until the next draw so another
        # renderer can reuse the loaded GLB when an effect is switched.
        if len(self.scene["layers"]) != 1 or self.scene["layers"][0]["type"] != "world":
            self.renderer = None
        self.schedule()
        self.queue_draw()

    def draw_scene(self, _, ctx):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        if w < 4 or h < 4:
            return
        ctx.save()
        radius = {"hero": 17, "tile": 12, "studio": 12}.get(self.mode, 0)
        if radius:
            rounded(ctx, w, h, radius)
            ctx.clip()
        try:
            if self.size != (w, h) or (not self.renderer and not self.error):
                self.size = (w, h)
                self.renderer = Renderer(self.scene, w, h, self.mode == "hero", previous=self.renderer)
                if self.mode == "tile":
                    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
                    self.renderer.draw(cairo.Context(surface), 0)
                    self.renderer = surface
            if self.mode == "tile" and not self.error:
                ctx.set_source_surface(self.renderer)
                ctx.paint()
            elif not self.error:
                self.renderer.draw(ctx, self.elapsed())
        except (ValueError, OSError, cairo.Error) as exc:
            self.error = str(exc)
            self.cancel()
            self.set_tooltip_text(self.error)
        if self.error:
            ctx.set_source_rgb(0.12, 0.13, 0.16)
            ctx.paint()
            ctx.set_source_rgb(1, 0.72, 0.65)
            ctx.move_to(18, h / 2)
            ctx.set_font_size(14)
            ctx.show_text("Preview unavailable · " + self.error.splitlines()[-1][:80])
        if self.mode == "hero":
            shade = cairo.LinearGradient(0, h, w * 0.50, h * 0.35)
            for position, alpha in [(0, 0.88), (0.44, 0.56), (1, 0)]:
                shade.add_color_stop_rgba(position, 0.016, 0.035, 0.075, alpha)
            ctx.set_source(shade)
            ctx.paint()
            shade = cairo.LinearGradient(0, h, 0, h * 0.55)
            shade.add_color_stop_rgba(0, 0, 0.01, 0.04, 0.42)
            shade.add_color_stop_rgba(1, 0, 0, 0, 0)
            ctx.set_source(shade)
            ctx.paint()
        if self.points:
            ctx.set_source_rgba(0.4, 1, 0.8, 0.9)
            for x, y in self.points:
                ctx.line_to(x * w, y * h)
            ctx.set_line_width(2)
            ctx.stroke()
            for x, y in self.points:
                ctx.arc(x * w, y * h, 3, 0, math.tau)
                ctx.fill()
        ctx.restore()
        if self.selected:
            rounded(ctx, w, h, radius, 1.5)
            ctx.set_source_rgb(0.38, 0.94, 0.82)
            ctx.set_line_width(3)
            ctx.stroke()
