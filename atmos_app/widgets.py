"""Shared native controls and preview widgets."""

import math
import time
from functools import lru_cache

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

from . import playback, scenes
from .render import Renderer, rgb
from .weather import Wind

CYAN = "#76deef"
SUN = "#ffbe85"
INK = "#1f1720"
WHITE = "#f1f4fc"
MUTED = "#acb6cd"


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
    color = color or (INK if "primary" in cls else CYAN if "active" in cls else WHITE)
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


def popover(anchor):
    # GtkPopover lives outside the content tree. Dispose it explicitly when
    # switching workspaces or closing the editor with a menu still open.
    pop = Gtk.Popover.new(anchor)
    handler = anchor.connect("destroy", lambda _: pop.destroy())
    pop.connect("destroy", lambda _: anchor.disconnect(handler))
    pop.connect("closed", lambda widget: GLib.idle_add(widget.destroy))
    return pop


def popup(anchor, options):
    pop = popover(anchor)
    content = margin(box(3, True), 6)
    pop.add(content)
    for name, symbol, callback in options:

        def select(fn=callback):
            pop.popdown()
            fn()

        control = button(name, symbol, select, "menuitem", size=16)
        control.get_child().set_halign(Gtk.Align.START)
        add(content, control)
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


class WindTrace(Gtk.DrawingArea):
    """A rolling 24-second slice of the same wind that drives the scene."""

    def __init__(self, preview):
        super().__init__()
        self.set_size_request(80, 62)
        self.set_tooltip_text("Wind over 24 seconds · The marker shows the current wind")
        self.get_accessible().set_name("Scene wind over 24 seconds")
        self.connect("draw", self.plot)
        self.scene = preview.scene
        self.seconds = 0.0
        preview.connect_after("draw", self.update)

    def update(self, preview, _ctx):
        # Follow the existing preview clock, including pause, resume and undo.
        seconds = preview.elapsed() if scenes.motion(preview.scene) == "animated" else 0
        if self.scene is not preview.scene or abs(seconds - self.seconds) >= 0.075:
            self.scene = preview.scene
            self.seconds = seconds
            self.queue_draw()

    def plot(self, _, ctx):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        wind = Wind(self.scene)
        start = max(0, self.seconds - 6)

        def point(t):
            return (5 + (w - 10) * (t - start) / 24, h * (0.5 - wind.velocity(t) / 5.3))

        ctx.set_line_width(1)
        ctx.set_source_rgba(*rgb(MUTED), 0.18)
        for i in range(13):
            x = round(5 + i * (w - 10) / 12) + 0.5
            ctx.move_to(x, 6)
            ctx.line_to(x, h - 6)
        ctx.move_to(0, h // 2 + 0.5)
        ctx.line_to(w, h // 2 + 0.5)
        ctx.stroke()
        for i in range(145):
            ctx.line_to(*point(start + i / 6))
        curve = ctx.copy_path()
        ctx.line_to(w - 5, h)
        ctx.line_to(5, h)
        fill = cairo.LinearGradient(0, 0, 0, h)
        fill.add_color_stop_rgba(0, *rgb(CYAN), 0.36)
        fill.add_color_stop_rgba(1, 0.42, 0.38, 0.95, 0)
        ctx.set_source(fill)
        ctx.fill()
        stroke = cairo.LinearGradient(0, 0, w, 0)
        stroke.add_color_stop_rgb(0, *rgb(CYAN))
        stroke.add_color_stop_rgb(1, 0.58, 0.51, 0.99)
        ctx.set_source(stroke)
        ctx.set_line_width(1.8)
        ctx.append_path(curve)
        ctx.stroke()
        x, y = point(self.seconds)
        ctx.set_source_rgba(*rgb(SUN), 0.6)
        ctx.set_line_width(1)
        ctx.move_to(x, 1)
        ctx.line_to(x, h - 1)
        ctx.stroke()
        ctx.arc(x, y, 4, 0, math.tau)
        ctx.set_source_rgb(*rgb(SUN))
        ctx.fill()


class FrameClock:
    """Drive a mapped GTK widget and exclude suspended time from its simulation."""

    def __init__(self, widget, elapsed=0):
        self.widget = widget
        self.frozen = elapsed
        self.timeout = self.tick = None

    def elapsed(self):
        return self.frozen if self.frozen is not None else time.monotonic() - self.started

    def stop(self):
        self.frozen = self.elapsed()
        if self.timeout:
            GLib.source_remove(self.timeout)
            self.timeout = None
        if self.tick:
            self.widget.remove_tick_callback(self.tick)
            self.tick = None

    def start(self, motion, fps):
        self.stop()
        if not fps:
            return
        self.widget.queue_draw()
        if motion == "still":
            return
        self.started = time.monotonic() - self.frozen
        self.frozen = None
        self.due = 0
        self.fps = fps if motion == "animated" else 0
        if self.fps >= 30:
            # A repeating 17 ms timer regularly misses a 60 Hz refresh.
            self.tick = self.widget.add_tick_callback(self.update)
        else:
            self.wait()

    def update(self, widget, clock):
        now = clock.get_frame_time() / 1_000_000
        if now + 0.001 >= self.due:
            widget.queue_draw()
            self.due = playback.next_frame(now, self.due, self.fps)
        return True

    def wait(self):
        # Sleep between slow frames. Clocks only show minutes or dates.
        now = time.monotonic()
        if self.fps:
            self.due = playback.next_frame(now, self.due, self.fps)
        else:
            self.due = now + playback.until_minute()
        self.timeout = GLib.timeout_add(math.ceil(1000 * (self.due - now)), self.redraw)

    def redraw(self):
        self.widget.queue_draw()
        self.wait()
        return False


class Preview(Gtk.DrawingArea):
    def __init__(self, scene, mode="framed", fps=playback.DEFAULT_FPS, selected=False):
        super().__init__()
        self.mode, self.fps, self.selected = mode, fps, selected
        self.renderer = self.size = self.error = None
        self.paused = False
        self.clock = FrameClock(self)
        self.focus_handler = None
        self.scene = scene
        self.points = None
        if mode != "tile":
            self.connect("map", self.mapped)
            self.connect("unmap", self.unmapped)
        self.connect("destroy", self.cleanup)
        self.connect("draw", self.draw_scene)

    def mapped(self, *_):
        window = self.get_toplevel()
        self.focus_handler = window, window.connect("notify::is-active", self.schedule)
        self.schedule()

    def unmapped(self, *_):
        if self.focus_handler:
            window, handler = self.focus_handler
            window.disconnect(handler)
            self.focus_handler = None
        self.clock.stop()

    def cleanup(self, *_):
        self.unmapped()
        self.renderer = None

    def schedule(self, *_):
        if self.paused or self.error or not self.focus_handler or not self.get_toplevel().is_active():
            self.clock.stop()
            return
        self.clock.start(scenes.motion(self.scene), self.fps)

    def elapsed(self):
        return self.clock.elapsed()

    def toggle(self):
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
        radius = {"tile": 7, "framed": 10}.get(self.mode, 0)
        if radius:
            rounded(ctx, w, h, radius)
            ctx.clip()
        try:
            if self.size != (w, h) or (not self.renderer and not self.error):
                self.size = (w, h)
                # AspectFrame has already fitted the composition to whole pixels.
                # Applying the source aspect a second time can crop an edge.
                scene = dict(self.scene, aspect=w / h) if self.mode == "framed" else self.scene
                self.renderer = Renderer(scene, w, h, self.mode == "tile", previous=self.renderer)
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
            self.clock.stop()
            self.set_tooltip_text(self.error)
        if self.error:
            ctx.set_source_rgb(0.12, 0.13, 0.16)
            ctx.paint()
            ctx.set_source_rgb(1, 0.72, 0.65)
            ctx.move_to(18, h / 2)
            ctx.set_font_size(14)
            ctx.show_text("Preview unavailable · " + self.error.splitlines()[-1][:80])
        if self.points:
            ctx.set_source_rgba(*rgb(CYAN), 0.9)
            for x, y in self.points:
                ctx.line_to(x * w, y * h)
            ctx.set_line_width(2)
            ctx.stroke()
            for x, y in self.points:
                ctx.arc(x * w, y * h, 3, 0, math.tau)
                ctx.fill()
        ctx.restore()
        if self.selected:
            rounded(ctx, w, h, radius, 1)
            ctx.set_source_rgb(*rgb(CYAN))
            ctx.set_line_width(2)
            ctx.stroke()
