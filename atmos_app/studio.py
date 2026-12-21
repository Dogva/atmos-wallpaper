"""Layer editor. The inspector is built from the same fields exposed to agents."""

import json
import os
from copy import deepcopy

from . import gltf, player, scenes
from .render import Renderer
from .widgets import (
    CYAN,
    MUTED,
    Gdk,
    Gtk,
    Pango,
    Preview,
    WindTrace,
    add,
    box,
    button,
    clear,
    entry,
    icon,
    label,
    margin,
    scroll,
)

SYMBOLS = {
    "world": "layers",
    "landscape": "mountain",
    "glow": "sun",
    "ripples": "waves",
    "beacon": "sun",
    "aurora": "audio-lines",
    "meteors": "sparkles",
    "orb": "circle",
    "rain": "cloud-rain",
    "clouds": "cloud",
    "trees": "trees",
    "snow": "snowflake",
    "text": "type",
    "clock": "clock-3",
    "waves": "waves",
    "glints": "sparkles",
    "fireflies": "sparkle",
    "stars": "star",
    "petals": "flower-2",
    "image": "image",
    "hills": "mountain",
    "birds": "bird",
    "tint": "palette",
    "program": "square-terminal",
    "cutout": "scan",
}


def code_box(text):
    view = Gtk.TextView(monospace=True, left_margin=16, right_margin=16, top_margin=14, bottom_margin=14)
    view.get_buffer().set_text(text)
    return view


def contents(view):
    buf = view.get_buffer()
    return buf.get_text(*buf.get_bounds(), True)


def copy_text(app, text):
    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    clipboard.set_text(text, -1)
    clipboard.store()
    app.toast("Copied to clipboard")


def color_button(value, callback):
    rgba = Gdk.RGBA()
    rgba.parse(value)
    chooser = Gtk.ColorButton.new_with_rgba(rgba)

    def chosen(widget):
        color = widget.get_rgba()
        callback("#" + "".join(f"{round(v * 255):02x}" for v in (color.red, color.green, color.blue)))

    chooser.connect("color-set", chosen)
    return chooser


def slider(name, spec, value, change, stacked=False):
    integer = spec.get("type") == "integer"
    scale = Gtk.Scale.new_with_range(
        Gtk.Orientation.HORIZONTAL, spec["minimum"], spec["maximum"], 1 if integer else 0.01
    )
    scale.set_value(value)
    scale.set_draw_value(False)
    title = label(name.replace("_", " ").capitalize(), "small")
    number = label(str(value) if integer else f"{value:.2f}", "small accent")
    number.set_width_chars(5)
    number.set_xalign(1)

    def update(widget):
        new = int(widget.get_value()) if integer else round(widget.get_value(), 2)
        number.set_text(str(new) if integer else f"{new:.2f}")
        change(new)

    scale.connect("value-changed", update)
    if stacked:
        return add(box(4, True), add(box(), (title,), number), scale)
    return add(box(7), title, (scale,), number)


class Studio:
    def __init__(self, app, draft):
        self.app = app
        self.key = None if draft else app.selected
        self.scene = deepcopy(draft if draft else app.items[self.key])
        self.initial = deepcopy(self.scene)
        self.index = len(self.scene["layers"]) - 1
        self.undo, self.redo = [], []
        self.last_edit = None
        self.trace = False
        self.root = box()
        self.title = entry(self.scene["name"], "Scene name", "scene-name")
        self.title.set_max_length(72)
        self.title.set_width_chars(5)
        self.title.set_tooltip_text("Edit scene name")
        self.title.connect("changed", lambda w: self.change(self.scene, "name", w.get_text(), redraw=False))
        self.back = button("", "undo-2", lambda: self.restore(self.undo, self.redo), "flat", "Undo")
        self.forward = button("", "redo-2", lambda: self.restore(self.redo, self.undo), "flat", "Redo")
        self.save_button = button(
            "Save copy" if self.key in scenes.STARTERS else "Save",
            "save",
            self.save,
            tip="Save to library (Ctrl+S)",
        )
        top = add(
            box(4),
            (self.title,),
            self.back,
            self.forward,
            button(
                "", "download", lambda: app.export(self.scene, self.preview.elapsed()), tip="Export PNG"
            ),
            self.save_button,
            button("Save & apply", "monitor", lambda: self.save(True), "primary"),
        )

        self.preview = Preview(self.scene, fps=app.prefs["fps"])
        self.preview.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.preview.connect("button-press-event", self.place)
        self.frame = Gtk.AspectFrame(
            xalign=0.5,
            yalign=0.5,
            ratio=self.scene.get("aspect", 16 / 9),
            obey_child=False,
            shadow_type=Gtk.ShadowType.NONE,
        )
        self.frame.add(self.preview)
        self.frame.set_size_request(360, 210)
        self.controls = box(4)
        self.hint = label("Select a layer to edit it.", "muted small", truncate=True)
        controls = add(
            box(10),
            self.controls,
            margin(box(cls="divider"), 4, 8),
            (self.hint,),
            button("Scene JSON", "brackets", self.json_view, "flat", color=MUTED, size=15),
        )
        self.weather = box(18)
        self.trace_view = WindTrace(self.preview)
        weather = add(box(15), icon("wind", CYAN), label("Environment", "h3"), (self.trace_view,))
        work = add(box(12, True), top, (self.frame,), controls, box(cls="divider"), weather, self.weather)
        inspector = margin(box(12, True), 18, 20)
        side = add(box(cls="rail"), (inspector,))
        side.set_size_request(344, -1)
        add(self.root, side, (margin(work, 26, 22),))
        self.add_button = button("", "plus", self.new_layer, "tiny", "Add a layer")
        self.layer_count = label("", "count")
        add(inspector, add(box(9), label("Layers", "h1"), self.layer_count, (box(),), self.add_button))
        self.layer_list = box(3, True)
        self.layer_scroll = scroll(self.layer_list)
        self.layer_scroll.set_propagate_natural_height(True)
        self.layer_scroll.set_max_content_height(200)
        add(inspector, self.layer_scroll, box(cls="divider"))
        self.tools = box(5)
        self.fields = box(14, True)
        self.field_scroll = scroll(self.fields)
        self.field_scroll.set_min_content_height(172)
        add(inspector, self.tools, (self.field_scroll,))
        self.rebuild()

    def dirty(self):
        return self.initial != self.scene or self.key is None

    def history(self, token=None):
        if not token or token != self.last_edit:
            self.undo.append((deepcopy(self.scene), self.index))
            self.undo = self.undo[-60:]
        self.last_edit = token
        self.redo.clear()
        self.history_buttons()

    def history_buttons(self):
        self.back.set_sensitive(bool(self.undo))
        self.forward.set_sensitive(bool(self.redo))

    def change(self, obj, key, value, redraw=True):
        if obj.get(key) == value:
            return
        self.history((id(obj), key))
        obj[key] = value
        if redraw:
            self.preview.refresh()

    def restore(self, source, dest):
        if source:
            dest.append((self.scene, self.index))
            self.scene, self.index = source.pop()
            self.preview.scene = self.scene
            self.title.set_text(self.scene["name"])
            self.rebuild()

    def rebuild(self):
        self.trace = False
        self.preview.points = None
        self.frame.set(0.5, 0.5, self.scene.get("aspect", 16 / 9), False)
        self.preview.refresh()
        self.last_edit = None
        self.history_buttons()
        self.render_layers()
        self.properties()
        self.render_weather()
        self.app.preview_controls(self.preview, self.controls, self.scene)

    def render_weather(self):
        clear(self.weather)

        def adjust(key, value):
            if "weather" not in self.scene:
                # Capture the original scene before inserting an optional section.
                weather = {}
                self.history((id(weather), key))
                self.scene["weather"] = weather
            self.change(self.scene["weather"], key, value)
            self.trace_view.queue_draw()

        for key, spec in scenes.WEATHER.items():
            value = self.scene.get("weather", {}).get(key, spec["default"])
            if key == "seed":
                seed = Gtk.SpinButton.new_with_range(spec["minimum"], spec["maximum"], 1)
                seed.set_numeric(True)
                seed.set_value(value)
                seed.get_accessible().set_name("Weather seed")
                seed.connect("value-changed", lambda w: adjust("seed", w.get_value_as_int()))
                add(self.weather, add(box(10), label("Seed", "small"), seed))
            else:
                control = slider(key, spec, value, lambda v, k=key: adjust(k, v), stacked=True)
                add(self.weather, (control,))
        self.weather.show_all()

    def render_layers(self):
        focused = self.app.get_focus()
        refocus = focused and focused.is_ancestor(self.layer_list)
        clear(self.layer_list)
        self.layer_count.set_text(str(len(self.scene["layers"])))
        for i in reversed(range(-1, len(self.scene["layers"]))):
            if i == -1:
                name, symbol = "Background", "image"
            else:
                layer = self.scene["layers"][i]
                name = layer.get("label") or layer["type"].capitalize()
                symbol = SYMBOLS[layer["type"]]
            selected = self.index == i
            control = button(
                name,
                symbol,
                lambda n=i: self.choose(n),
                "layer active" if selected else "layer",
                color=CYAN if selected else MUTED,
                size=16,
            )
            control.set_tooltip_text(name)
            text = control.get_child().get_children()[-1]
            text.set_ellipsize(Pango.EllipsizeMode.END)
            text.set_max_width_chars(1)
            text.set_hexpand(True)
            control.get_child().set_halign(Gtk.Align.FILL)
            if selected:
                selected_control = control
            row = add(box(3), (control,))
            if i >= 0:
                visible = layer.get("visible", True)
                add(
                    row,
                    button(
                        "",
                        "eye" if visible else "eye-off",
                        lambda n=i: self.toggle(n),
                        "flat tiny",
                        "Hide layer" if visible else "Show layer",
                        color=MUTED if visible else "#666977",
                        size=16,
                    ),
                )
            add(self.layer_list, row)
        self.layer_list.show_all()
        if refocus:
            selected_control.grab_focus()

    def choose(self, index):
        self.index = index
        self.last_edit = None
        self.trace = False
        self.preview.points = None
        self.render_layers()
        self.properties()
        self.preview.queue_draw()

    def toggle(self, index):
        self.history()
        layer = self.scene["layers"][index]
        layer["visible"] = not layer.get("visible", True)
        self.preview.refresh()
        self.render_layers()
        self.app.preview_controls(self.preview, self.controls, self.scene)
        # Propagate eye switches on an applied custom scene without saving other draft edits.
        if self.key and self.key not in scenes.STARTERS and player.active(self.key):
            original = deepcopy(self.initial)
            if len(original["layers"]) == len(self.scene["layers"]):
                for old, new in zip(original["layers"], self.scene["layers"]):
                    if old["type"] != new["type"]:
                        return
                    old["visible"] = new.get("visible", True)
                scenes.save(original, self.key)
                self.initial = original
                player.update_active(self.key, self.key)
                self.app.toast("Visibility saved on your desktop")

    def new_layer(self):
        if len(self.scene["layers"]) >= 24:
            self.app.toast("This scene has reached 24 layers.")
            return
        dialog = Gtk.Dialog(title="Add a layer", transient_for=self.app, modal=True)
        grid = margin(Gtk.Grid(column_spacing=9, row_spacing=9, column_homogeneous=True), 22)
        dialog.get_content_area().add(grid)
        options = list(scenes.KINDS)
        for i, kind in enumerate(options):
            btn = button(
                "3D scene" if kind == "world" else kind.capitalize(),
                SYMBOLS[kind],
                lambda index=i: dialog.response(index + 1),
            )
            btn.get_child().set_halign(Gtk.Align.START)
            grid.attach(btn, i % 3, i // 3, 1, 1)
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        if response < 1:
            return
        kind = options[response - 1]
        layer = {"type": kind}
        if kind == "world":
            if any(l["type"] == "world" for l in self.scene["layers"]):
                self.app.toast("Use Replace GLB on the existing 3D environment.")
                return
            key = self.model_path()
            if not key:
                return
            layer.update(model=key, label="3D environment")
            if gltf.load(key).projection:
                layer.update(rain=True, fireflies=True)
        if kind == "landscape":
            if any(l["type"] == kind for l in self.scene["layers"]):
                self.app.toast("Edit the existing landscape to switch scenes.")
                return
            key = self.scene["background"].get("image")
            layer["image"] = key if key in scenes.LANDSCAPES else next(iter(scenes.LANDSCAPES))
        if kind == "image":
            key = self.image()
            if not key:
                return
            layer["image"] = key
        if kind == "program":
            if any(l["type"] == kind for l in self.scene["layers"]):
                self.app.toast("Edit the existing program layer to add code.")
                return
            layer["code"] = (scenes.ROOT / "examples/koi-pond.py").read_text()
        if kind == "cutout":
            layer["points"] = [[0.3, 0.3], [0.7, 0.3], [0.7, 0.7], [0.3, 0.7]]
        self.history()
        self.index = len(self.scene["layers"])
        self.scene["layers"].append(layer)
        self.rebuild()
        self.layer_scroll.get_vadjustment().set_value(0)

    def move(self, direction):
        self.history()
        layers = self.scene["layers"]
        layer = layers.pop(self.index)
        if direction:
            self.index += direction
            layers.insert(self.index, layer)
        else:
            self.index = min(self.index, len(layers) - 1)
        self.rebuild()

    def properties(self):
        clear(self.tools)
        clear(self.fields)
        self.field_scroll.get_vadjustment().set_value(0)
        self.hint.set_text("Choose a background or add a layer with +")
        if self.index < 0:
            self.background()
        else:
            layer = self.scene["layers"][self.index]
            kind = layer["type"]
            if "x" in scenes.KINDS[kind]:
                self.hint.set_text(f"Click the preview to position {layer.get('label') or kind}.")
            else:
                self.hint.set_text("Use the eye beside any layer to toggle it.")
            up = button("", "arrow-up", lambda: self.move(1), "flat tiny", "Move forward", MUTED, 16)
            down = button("", "arrow-down", lambda: self.move(-1), "flat tiny", "Move backward", MUTED, 16)
            up.set_sensitive(self.index < len(self.scene["layers"]) - 1)
            down.set_sensitive(self.index > 0)
            add(
                self.tools,
                (label(kind.capitalize(), "h3"),),
                up,
                down,
                button("", "trash-2", lambda: self.move(0), "flat tiny", "Remove layer", MUTED, 16),
            )
            values = scenes.expanded(layer)
            if kind == "world":
                self.hint.set_text("Use Object motion to animate a mesh.")
                self.model_fields(layer, values)
            else:
                for key, spec in scenes.FIELDS[kind].items():
                    if (
                        kind == "landscape"
                        and key in scenes.LANDSCAPE_EFFECTS
                        and key not in scenes.LANDSCAPES[layer["image"]]
                    ):
                        continue
                    if key != "visible":
                        self.field(layer, key, spec, values[key])
        self.tools.show_all()
        self.fields.show_all()

    def model_path(self):
        path = self.app.choose_file("Import Blender scene", ["glb"])
        if path:
            try:
                return gltf.import_scene(path)["layers"][0]["model"]
            except (OSError, ValueError) as exc:
                self.app.message("Cannot open the 3D environment", exc)

    def model_fields(self, layer, values):
        def replace():
            key = self.model_path()
            if key:
                self.history()
                layer.update(model=key, objects={})
                if gltf.load(key).projection:
                    layer.update(rain=True, fireflies=True)
                self.rebuild()

        model = gltf.load(layer["model"])
        add(
            self.fields,
            None if model.projection else button("Object motion", "move", lambda: self.bind_object(layer)),
            button("Replace GLB", "upload", replace),
        )

        def field(key):
            self.field(layer, key, scenes.FIELDS["world"][key], values[key])

        add(self.fields, label("SIMULATION", "caption"))
        for effect in gltf.controls(layer):
            field(effect)
        if model.projection and model.projection.simulated:
            for key in ("humidity", "headlight_power", "streetlight_power", "idle"):
                field(key)
        for key in ("density", "speed"):
            field(key)
        if model.projection:
            add(self.fields, label("Camera matched to the photo", "small"))
            for key in ("opacity", "label"):
                field(key)
            return
        add(self.fields, label("CAMERA & SUN", "caption"))
        if model.camera is not None:
            field("camera")
        for key in ("yaw", "pitch", "zoom", "sun", "elevation", "opacity", "label"):
            field(key)

    def bind_object(self, layer):
        model = gltf.load(layer["model"])
        dialog = Gtk.Dialog(title="Object motion", transient_for=self.app, modal=True)
        dialog.set_default_size(435, 340)
        column = margin(box(14, True), 20)
        dialog.get_content_area().add(column)
        objects = Gtk.ComboBoxText()
        for i, name in model.names.items():
            if "mesh" in model.nodes[i] or model.nodes[i].get("children"):
                objects.append(str(i), f"{i}  ·  {name[:42]}")
        modes = Gtk.ComboBoxText()
        names = {
            "static": "Static",
            "wind": "Wind bending",
            "water": "Reflecting water",
            "light": "Emissive light",
            "float": "Float on water",
            "spin": "Spin around local Y",
            "freeze": "Freeze animation",
            "hidden": "Hide object",
        }
        for mode in gltf.MODES:
            modes.append(mode, names[mode])
        hints = {
            "wind": "Bends the upper vertices with the scene wind. Keep the trunk or roots at the bottom.",
            "water": "Use a horizontal surface. Its origin sets the water level for the reflection.",
            "light": "Adds warm light to the material when lighting is enabled.",
            "spin": "Rotate around the object origin. Place the pivot in Blender first.",
            "float": "Adds a gentle vertical bob in world space.",
            "freeze": "Keep this object at its original pose, ignoring its animation tracks.",
            "hidden": "Hides this object and all of its children.",
            "static": "Use the exported transform and any enabled Blender animation.",
        }
        hint = label("", "muted small", wrap=True)
        modes.connect("changed", lambda w: hint.set_text(hints.get(w.get_active_id(), "")))

        def changed(widget):
            key = widget.get_active_id()
            modes.set_active_id(layer.get("objects", {}).get(key, model.modes[int(key)]))

        objects.connect("changed", changed)
        objects.set_active(0)
        add(column, label("Blender object", "h3"), objects, label("Behavior", "h3"), modes, hint)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Update object", Gtk.ResponseType.OK)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            key = objects.get_active_id()
            mode = modes.get_active_id()
            self.history()
            layer.setdefault("objects", {})[key] = mode
            if mode in ("wind", "spin", "float", "water", "light"):
                layer["lights" if mode == "light" else mode] = True
            self.rebuild()
        dialog.destroy()

    def field(self, layer, key, spec, value):
        def update(new):
            if layer["type"] == "world" and key not in ("label", "opacity"):
                self.change(layer, key, new, redraw=False)
                renderer = self.preview.renderer
                if renderer:
                    for active, data in renderer.dynamic:
                        if active["type"] == "world":
                            active[key] = new
                            data.last = None
                            self.preview.schedule()
                            self.preview.queue_draw()
                            return
                self.preview.refresh()
            else:
                self.change(layer, key, new, redraw=key != "label")
            if key == "label":
                self.render_layers()

        if key == "code":
            add(self.fields, button("Edit Python", "square-terminal", lambda: self.program(layer)))
        elif key == "points":
            add(self.fields, button("Trace new outline", "scan", self.outline))
        elif key == "image" and "enum" not in spec:
            add(self.fields, button("Replace image", "image", lambda: update(self.image() or value)))
        elif key in ("color", "shadow"):
            add(self.fields, add(box(), (label(key.capitalize(), "small"),), color_button(value, update)))
        elif spec.get("type") in ("number", "integer"):
            add(self.fields, slider(key, spec, value, update))
        elif spec.get("type") == "boolean":
            toggle = Gtk.Switch(active=value)
            toggle.connect("notify::active", lambda w, _: update(w.get_active()))
            title = key.capitalize() if layer["type"] == "landscape" else gltf.effect_label(layer, key)
            add(self.fields, add(box(), (label(title, "small"),), toggle))
        elif "enum" in spec:
            combo = Gtk.ComboBoxText()
            for item in spec["enum"]:
                combo.append(item, item)
            combo.set_active_id(value)

            def choose(widget):
                update(widget.get_active_id())
                if layer["type"] == "landscape":
                    self.properties()

            combo.connect("changed", choose)
            add(self.fields, combo)
        else:
            field = entry(value, "Layer name" if key == "label" else "Text")
            field.set_max_length(spec["maxLength"])
            field.connect("changed", lambda w: update(w.get_text()))
            add(self.fields, field)

    def image(self):
        path = self.app.choose_file("Choose an image", ["png", "jpg", "jpeg", "webp"])
        if path:
            try:
                return scenes.add_image(path)
            except ValueError as exc:
                self.app.message("Cannot load this image", exc)

    def background(self):
        add(self.tools, label("Background", "h3"))

        def replace(image=False):
            if image:
                key = self.image()
                if not key:
                    return
                bg = {"image": key}
            else:
                bg = {"colors": ["#182241", "#357e9b", "#e0d2ae"], "angle": 90}
            self.change(self.scene, "background", bg)
            self.properties()

        add(
            self.fields,
            add(
                box(8),
                (button("Image", "image", lambda: replace(True)),),
                (button("Gradient", "palette", replace),),
            ),
        )
        bg = self.scene["background"]
        if "colors" in bg:
            row = box(8)

            def recolor(i, color):
                colors = bg["colors"].copy()
                colors[i] = color
                self.change(bg, "colors", colors)

            for i, value in enumerate(bg["colors"]):
                add(row, (color_button(value, lambda color, n=i: recolor(n, color)),))
            add(
                self.fields,
                row,
                slider(
                    "Angle",
                    scenes.number(90, 0, 360),
                    bg.get("angle", 90),
                    lambda v: self.change(bg, "angle", v),
                ),
            )
        add(
            self.fields,
            slider(
                "Thumbnail crop",
                scenes.number(0.5),
                self.scene.get("focus", 0.5),
                lambda v: self.change(self.scene, "focus", v),
            ),
        )

    def place(self, preview, event):
        if self.index < 0 or event.button != 1:
            return
        x = round(event.x / preview.get_allocated_width(), 4)
        y = round(event.y / preview.get_allocated_height(), 4)
        layer = self.scene["layers"][self.index]
        if self.trace:
            if len(preview.points) < 256:
                preview.points.append([x, y])
            preview.queue_draw()
        elif "x" in scenes.KINDS[layer["type"]]:
            self.history()
            layer.update(x=x, y=y)
            preview.refresh()
            self.properties()

    def outline(self):
        self.trace = True
        self.hint.set_text("Click around the foreground, then finish the outline.")
        self.preview.points = []
        clear(self.fields)

        def finish():
            if len(self.preview.points) < 3:
                self.app.toast("Click at least three points.")
                return
            self.change(self.scene["layers"][self.index], "points", self.preview.points)
            self.choose(self.index)

        add(
            self.fields,
            button("Finish outline", "check", finish, "primary"),
            button("Cancel", "x", lambda: self.choose(self.index)),
        )
        self.fields.show_all()

    def program(self, layer):
        def accept(code):
            test = scenes.program_scene("Test", code)
            if os.name == "nt":
                from .windows_program import approve, trusted

                if not trusted(code):
                    if not self.app.message(
                        "Trust this Python program?",
                        "On Windows this code runs with your account’s permissions. It can access files "
                        "and the network. Only run code you have reviewed and trust.",
                        "Trust and run",
                    ):
                        return
                    approve(code)
            Renderer(test, 480, 270).frame(0.2)
            self.change(layer, "code", code)
            self.preview.refresh()

        self.edit_code("Python scene · update(dt, wind) and draw(ctx)", layer["code"], accept)

    def json_view(self):
        def accept(code):
            updated = scenes.validate(json.loads(code))
            self.history()
            self.scene = updated
            self.preview.scene = updated
            self.title.set_text(updated["name"])
            self.index = len(updated["layers"]) - 1
            self.rebuild()

        self.edit_code("Scene JSON", json.dumps(self.scene, indent=2, ensure_ascii=False), accept)

    def edit_code(self, title, text, accept):
        dialog = Gtk.Dialog(title=title, transient_for=self.app, modal=True)
        dialog.set_default_size(820, 600)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Update preview", Gtk.ResponseType.OK)
        view = code_box(text)
        dialog.get_content_area().pack_start(scroll(view, True), True, True, 0)
        dialog.show_all()
        while dialog.run() == Gtk.ResponseType.OK:
            try:
                accept(contents(view))
                break
            except (ValueError, OSError) as exc:
                self.app.message("Check your scene", exc)
        dialog.destroy()

    def save(self, apply=False):
        try:
            if self.preview.error:
                raise ValueError(self.preview.error)
            self.key = scenes.save(self.scene, None if self.key in scenes.STARTERS else self.key)
            self.initial = deepcopy(self.scene)
            self.app.selected = self.key
            self.app.persist()
            self.app.items = scenes.library()
            self.save_button.get_child().get_children()[-1].set_text("Save")
            if apply:
                self.app.apply(self.key)
            elif player.active(self.key):
                player.update_active(self.key, self.key)
                self.app.toast("Saved and updated on your desktop")
            else:
                self.app.toast("Saved to your library")
        except (ValueError, OSError) as exc:
            self.app.message("Could not save this scene", exc)


def agent_panel(app):
    instructions = margin(box(14, True), 20, 24)
    left = add(box(cls="rail"), (scroll(instructions),))
    left.set_size_request(336, -1)

    def note(text):
        field = label(text, "muted", wrap=True)
        field.set_max_width_chars(31)
        return field

    exe = str(scenes.CLI)
    config = json.dumps({"mcpServers": {"atmos": {"command": exe, "args": ["mcp"]}}}, indent=2)
    add(
        instructions,
        label("Agent tools", "h1"),
        label("CONNECTION", "caption"),
        note("Connect an MCP client to your local wallpaper library, layer controls and renderer."),
        button("Copy MCP configuration", "copy", lambda: copy_text(app, config), "primary"),
        box(cls="divider"),
        label("COMMAND LINE", "caption"),
        note("Copy a starter prompt with the Atmos command and the selected scene’s ID."),
    )
    prompt = (
        f"Use the local Atmos wallpaper tools at {exe}. Read {scenes.ROOT / 'AGENTS.md'}. "
        f"Start from scene {app.selected}. Render a preview and show it to me before applying anything."
    )
    add(
        instructions,
        button("Copy agent prompt", "copy", lambda: copy_text(app, prompt)),
        button("Copy scene schema", "file-json", lambda: copy_text(app, json.dumps(scenes.SCHEMA))),
        button(
            "Open developer guide",
            "square-arrow-out-up-right",
            lambda: Gtk.show_uri_on_window(app, (scenes.ROOT / "AGENTS.md").as_uri(), Gdk.CURRENT_TIME),
        ),
        (box(),),
        label("Local tools · No API key needed", "small accent"),
    )
    editor = margin(box(16, True), 26, 24)
    view = code_box(json.dumps(app.items[app.selected], indent=2, ensure_ascii=False))

    def load():
        try:
            app.open("Studio", scenes.validate(json.loads(contents(view))))
        except ValueError as exc:
            app.message("Invalid scene", exc)

    actions = add(
        box(8),
        button("Copy", "copy", lambda: copy_text(app, contents(view)), "flat"),
        button("Open in Studio", "sliders-horizontal", load),
    )
    actions.set_valign(Gtk.Align.CENTER)
    name = label(app.items[app.selected]["name"], "h1", truncate=True)
    add(
        editor,
        add(box(8), (add(box(5, True), name, label("SCENE JSON", "caption")),), actions),
        (scroll(view, True),),
    )
    return add(box(), left, (editor,))
