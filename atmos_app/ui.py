"""Atmos's native library and desktop controls."""

import json
import os
from pathlib import Path

from gi.repository import Gio

from . import __version__, gltf, player, scenes
from .render import Renderer, load_font
from .widgets import (
    INK,
    MINT,
    MUTED,
    WHITE,
    Gdk,
    GdkPixbuf,
    GLib,
    Gtk,
    Preview,
    add,
    box,
    button,
    clear,
    entry,
    icon,
    icon_data,
    label,
    margin,
    overlay,
    popup,
    scroll,
    style,
)

START, END, CENTER = Gtk.Align.START, Gtk.Align.END, Gtk.Align.CENTER


class App(Gtk.Window):
    def __init__(self):
        super().__init__(title="Atmos")
        monitor = Gdk.Display.get_default().get_primary_monitor() or Gdk.Display.get_default().get_monitor(
            0
        )
        area = monitor.get_workarea()
        self.set_default_size(min(1300, area.width - 40), min(866, area.height - 108))
        self.set_size_request(940, 630)
        icon_path = str(scenes.ASSETS / "atmos.svg")
        self.set_icon_list([
            GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_path, size, size, True)
            for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)
        ])
        self.prefs = scenes.settings()
        self.selected = self.prefs["selected"]
        self.items = scenes.library()
        self.query, self.filter, self.order = "", "All wallpapers", "Recent"
        self.page, self.studio = "", None
        self.notice_timer = None
        self.header = style(Gtk.EventBox(), "headingbar")
        self.set_titlebar(self.header)
        self.stage = Gtk.Overlay()
        self.content = style(box(0, True), "base")
        self.stage.add(self.content)
        self.add(self.stage)
        self.notice = style(label(""), "toast")
        self.notice.set_no_show_all(True)
        overlay(self.stage, self.notice, CENTER, END, 30)
        self.connect("delete-event", lambda *_: not self.can_leave())
        self.connect("destroy", Gtk.main_quit)
        self.connect("key-press-event", self.key)
        self.connect("focus-in-event", self.refresh_library)
        self.open("Library")

    def refresh_library(self, *_):
        # Pick up scenes created by an agent while this window was in the background.
        if self.page == "Library":
            current = scenes.library()
            if current != self.items:
                self.items = current
                self.select(self.selected if self.selected in current else next(iter(current)))
            self.status_button.set_visible(player.control()["state"] != "stopped")

    def key(self, _, event):
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and event.keyval == Gdk.KEY_f and self.page == "Library":
            self.search.grab_focus()
        elif ctrl and event.keyval == Gdk.KEY_s and self.studio:
            self.studio.save()
        elif ctrl and event.keyval == Gdk.KEY_n:
            self.new()
        elif event.keyval == Gdk.KEY_F11:
            self.fullscreen_preview(self.studio.scene if self.studio else self.items[self.selected])
        else:
            return False
        return True

    def toast(self, text):
        if self.notice_timer:
            GLib.source_remove(self.notice_timer)
        self.notice.set_text(text)
        self.notice.show()

        def dismiss():
            self.notice.hide()
            self.notice_timer = None

        self.notice_timer = GLib.timeout_add(3200, dismiss)

    def message(self, title, text, confirm=None):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, text=title)
        dialog.format_secondary_text(str(text)[:900])
        dialog.add_button("Cancel" if confirm else "OK", Gtk.ResponseType.CANCEL)
        if confirm:
            dialog.add_button(confirm, Gtk.ResponseType.OK)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    def can_leave(self):
        return (
            not self.studio
            or not self.studio.dirty()
            or self.message("Discard unsaved changes?", "Save in Studio to keep these edits.", "Discard")
        )

    def persist(self):
        self.prefs["selected"] = self.selected
        scenes.write_json(scenes.HOME / "settings.json", self.prefs)

    def open(self, page, draft=None, force=False):
        if page == "Studio" and self.studio and not draft:
            return
        if not force and not self.can_leave():
            return
        self.page = page
        self.studio = None
        self.items = scenes.library()
        if self.selected not in self.items:
            self.selected = next(iter(self.items))
        clear(self.content)
        self.build_header()
        if page == "Library":
            self.library()
        elif page == "Studio":
            from .studio import Studio

            self.studio = Studio(self, draft)
            add(self.content, (self.studio.root,))
        else:
            from .studio import agent_panel

            add(self.content, (agent_panel(self),))
        self.show_all()

    def build_header(self):
        clear(self.header)
        row = margin(box(6), 21, 0)
        row.set_size_request(-1, 68)
        row.set_valign(CENTER)
        self.header.add(row)
        logo = Gtk.Image.new_from_pixbuf(
            GdkPixbuf.Pixbuf.new_from_file_at_scale(str(scenes.ASSETS / "atmos.svg"), 35, 35, True)
        )
        name = label("Atmos", "brand")
        name.set_margin_end(32)
        add(row, logo, name)
        for page, symbol in [
            ("Library", "layout-grid"),
            ("Studio", "sliders-horizontal"),
            ("Agent tools", "square-terminal"),
        ]:
            current = self.page == page
            b = button(
                page,
                symbol,
                lambda p=page: self.open(p),
                "nav active" if current else "nav",
                color=MINT if current else MUTED,
            )
            b.set_valign(CENTER)
            add(row, b)
        add(row, (box(),))
        self.status_button = button("Desktop", "monitor", self.settings, "flat", "Manage playback")
        self.status_button.set_no_show_all(True)
        self.status_button.get_child().show_all()
        self.status_button.set_visible(player.control()["state"] != "stopped")
        self.settings_button = button("", "settings", self.settings, "flat", "Settings", MUTED, 19)
        divider = margin(box(cls="divider"), 9, 24)
        controls = [
            self.status_button,
            button("New scene", "plus", self.new, tip="New scene (Ctrl+N)"),
            self.settings_button,
            divider,
            button("", "minus", self.iconify, "flat tiny", "Minimize", MUTED, 16),
            button(
                "",
                "square",
                lambda: self.unmaximize() if self.is_maximized() else self.maximize(),
                "flat tiny",
                "Maximize",
                MUTED,
                13,
            ),
            button(
                "",
                "x",
                self.close,
                "flat tiny close",
                "Close to tray during playback" if os.name == "nt" else "Close",
                MUTED,
                17,
            ),
        ]
        for b in controls:
            if b != divider:
                b.set_valign(CENTER)
            add(row, b)
        self.header.show_all()

    def new(self):
        self.open(
            "Studio",
            {
                "name": "Untitled scene",
                "background": {"colors": ["#152445", "#765dae", "#f99777"], "angle": 90},
                "layers": [],
            },
        )

    def library(self):
        body = margin(box(0, True), 32, 0)
        self.library_scroll = scroll(body)
        self.library_scroll.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.library_scroll.drag_dest_add_uri_targets()
        self.library_scroll.connect("drag-data-received", self.drop_model)
        add(self.content, (self.library_scroll,))
        self.hero = Gtk.Overlay()
        self.body_width = 0
        self.hero.set_margin_top(24)
        self.hero.set_margin_bottom(26)
        add(body, self.hero)
        self.build_hero()
        self.tabs = box(3, cls="switcher")
        self.build_tabs()
        self.search = entry(self.query, "Search wallpapers", "search")
        self.search.set_width_chars(19)
        self.search.set_icon_from_pixbuf(Gtk.EntryIconPosition.PRIMARY, icon_data("search", MUTED, 16))
        self.search.connect("changed", self.search_change)
        self.sort_button = button("", "arrow-down-wide-narrow", self.sort, tip="Sort library")
        toolbar = add(
            box(10),
            self.tabs,
            (box(),),
            self.search,
            self.sort_button,
            button("Import", "upload", self.import_file, tip="Choose a file or drop a GLB into the Library"),
        )
        toolbar.set_margin_bottom(20)
        add(body, toolbar)
        self.grid = Gtk.Grid(column_spacing=19, row_spacing=16, column_homogeneous=True)
        self.grid.set_margin_bottom(22)
        add(body, self.grid)
        self.columns = 4
        self.tile_height = 160
        self.build_cards()
        body.connect("size-allocate", self.layout)

    def layout(self, body, allocation):
        width = allocation.width
        if self.body_width != width:
            self.body_width = width
            GLib.idle_add(self.resize_library, body, width)

    def resize_library(self, body, width):
        # GTK can discard size requests made inside a size-allocate callback.
        if self.page != "Library" or self.hero.get_parent() != body or self.body_width != width:
            return
        self.size_hero()
        columns = max(3, min(6, (width + 30) // 286))
        self.tile_height = round((width - (columns - 1) * 19) / columns * 9 / 16)
        if self.columns != columns:
            self.columns = columns
            self.build_cards()
        else:
            for tile in self.tiles:
                tile.set_size_request(-1, self.tile_height)

    def size_hero(self):
        width = self.body_width or self.get_default_size().width - 64
        if self.prepared:
            height = max(310, min(570, round((width - 328) / self.preview.scene.get("aspect", 16 / 9))))
        else:
            height = max(274, min(468, round(width * 0.302)))
        self.hero.set_size_request(-1, height)

    def build_hero(self, keep_time=False):
        if keep_time:
            prior = self.preview
            renderer = prior.renderer
        clear(self.hero)
        scene = self.items[self.selected]
        rate = scenes.motion(scene)
        self.prepared = gltf.prepared(scene)
        self.preview = Preview(scene, "studio" if self.prepared else "hero", self.prefs["fps"])
        self.size_hero()
        if keep_time:
            self.preview.renderer = renderer
            self.preview.started, self.preview.frozen = prior.started, prior.frozen
            self.preview.paused = prior.paused
        self.live = label("LIVE PREVIEW" if rate != "still" else "STILL PREVIEW", "overline")
        if self.preview.paused:
            self.live.set_text("PAUSED")
        tag = add(box(7, cls="live"), label("●", "dot"), self.live)
        actions = box(10, self.prepared)
        star = self.selected in self.prefs["favorites"]
        world = next((layer for layer in scene["layers"] if layer["type"] == "world"), None)
        effects = None
        if world or any(l["type"] == "landscape" for l in scene["layers"]):
            effects = button("3D effects" if world else "Effects", "layers", cls="glass big")
            effects.connect("clicked", self.quick_controls)
        favorite = button(
            "",
            "heart",
            lambda: self.favorite(self.selected),
            "glass",
            "Toggle favorite",
            MINT if star else WHITE,
            19,
            star,
        )
        add(
            actions,
            button("Apply wallpaper", "monitor", lambda: self.apply(self.selected), "primary big"),
            effects,
            button("Customize", "sliders-horizontal", lambda: self.open("Studio"), "glass big"),
            None if self.prepared else favorite,
        )
        self.hero_tools = box(8)
        self.preview_controls(self.preview, self.hero_tools, scene, True)
        if self.prepared:
            # Keep every pixel visible. A panoramic crop or shading behind
            # overlaid controls would change the composition and lighting.
            frame = Gtk.AspectFrame(
                ratio=scene.get("aspect", 16 / 9), obey_child=False, shadow_type=Gtk.ShadowType.NONE
            )
            frame.add(self.preview)
            side = box(0, True, "panel")
            side.set_size_request(308, -1)
            details = add(
                box(12, True),
                add(box(8), tag, (box(),), favorite),
                (box(),),
                label(scene["name"], "h1", truncate=True),
                add(box(8), icon("layers"), label("Live simulation", "muted"), (box(),), self.hero_tools),
                (box(),),
                actions,
            )
            add(side, (margin(details, 20),))
            self.hero.add(add(box(20), (frame,), side))
            self.hero.show_all()
            return
        self.hero.add(self.preview)
        overlay(self.hero, tag, START, START, 23)
        title = label(scene["name"], "headline", truncate=True)
        title.set_max_width_chars(27)
        info = add(
            box(8),
            icon("audio-lines" if rate != "still" else "image", WHITE, 16),
            label({"still": "Still", "animated": "Animated", "clock": "Clock"}[rate], "metatext"),
            label("·", "metatext"),
            icon("layers", WHITE, 15),
            label(
                "3D environment"
                if world
                else f"{len(scene['layers'])} layer" + ("" if len(scene["layers"]) == 1 else "s"),
                "metatext",
            ),
        )
        text = add(box(6, True), title, info, actions)
        actions.set_margin_top(15)
        overlay(self.hero, text, START, END, 31)
        overlay(self.hero, self.hero_tools, END, END, 23)
        self.hero.show_all()

    def preview_controls(self, preview, holder, scene, hero=False, fullscreen=None):
        clear(holder)

        def toggle():
            preview.toggle()
            if hero:
                self.live.set_text("PAUSED" if preview.paused else "LIVE PREVIEW")
            self.preview_controls(preview, holder, scene, hero, fullscreen)

        cls = "glass" if hero or fullscreen else "flat"
        if hero and scene["layers"] and not any(l["type"] == "world" for l in scene["layers"]):
            quick = button("", "layers", cls=cls, tip="Toggle scene layers")
            quick.connect("clicked", self.quick_controls)
            add(holder, quick)
        if scenes.motion(scene) != "still":
            add(
                holder,
                button(
                    "",
                    "play" if preview.paused else "pause",
                    toggle,
                    cls,
                    "Play preview" if preview.paused else "Pause preview",
                    size=16,
                ),
            )
        if fullscreen:
            add(holder, button("", "x", fullscreen.destroy, cls, "Close preview"))
        else:
            add(
                holder,
                button("", "maximize", lambda: self.fullscreen_preview(scene), cls, "Full screen (F11)"),
            )
        holder.show_all()

    def quick_controls(self, anchor):
        pop = Gtk.Popover.new(anchor)
        shell = margin(box(12, True), 16)
        pop.add(shell)
        add(shell, label("Scene layers", "h2"))
        choices = box(9, True)
        view = scroll(choices)
        layers = self.items[self.selected]["layers"]
        world = next((layer for layer in layers if layer["type"] == "world"), None)
        extras = gltf.controls(world) if world else []
        landscape = next((l for l in layers if l["type"] == "landscape"), None)
        fields = scenes.LANDSCAPES[landscape["image"]] if landscape else ()
        view.set_size_request(270, min(330, 35 * (len(layers) + len(extras) + len(fields))))
        add(shell, view, label("Changes save automatically.", "muted small"))

        def update(switch, _, index):
            self.selected = player.toggle(self.selected, str(index), switch.get_active())["id"]
            self.items = scenes.library()
            self.persist()
            self.preview.scene = self.items[self.selected]
            self.preview.refresh()

        for field in fields:
            switch = Gtk.Switch(active=landscape.get(field, True))
            switch.connect("notify::active", update, "landscape." + field)
            add(choices, add(box(8), (label(field.capitalize()),), switch))
        for field in extras:
            switch = Gtk.Switch(active=world.get(field, gltf.DEFAULTS[field]))
            switch.connect("notify::active", update, "world." + field)
            add(choices, add(box(8), (label(gltf.effect_label(world, field)),), switch))
        for i, layer in reversed(list(enumerate(layers))):
            toggle = Gtk.Switch(active=layer.get("visible", True))
            toggle.connect("notify::active", update, i)
            add(
                choices,
                add(
                    box(8),
                    (label(layer.get("label") or layer["type"].capitalize(), truncate=True),),
                    toggle,
                ),
            )

        def done(*_):
            pop.destroy()
            if self.page == "Library":
                self.build_hero(keep_time=True)
                self.build_cards()

        pop.connect("closed", lambda *_: GLib.idle_add(done))
        pop.show_all()
        pop.popup()

    def fullscreen_preview(self, scene):
        previous = self.studio.preview if self.studio else self.preview
        previous.cancel()
        win = Gtk.Window(transient_for=self, modal=True)
        win.connect("destroy", lambda *_: previous.schedule())
        win.set_decorated(False)
        win.fullscreen()
        stage = Gtk.Overlay()
        win.add(stage)
        preview = Preview(scene, "fullscreen", self.prefs["fps"])
        preview.started = previous.started
        preview.frozen = previous.frozen
        preview.paused = previous.paused
        stage.add(preview)
        controls = box(8)
        self.preview_controls(preview, controls, scene, fullscreen=win)
        overlay(stage, controls, END, END, 24)

        def key(_, event):
            if event.keyval in (Gdk.KEY_F11, Gdk.KEY_Escape):
                win.destroy()
            elif event.keyval == Gdk.KEY_space:
                preview.toggle()
                self.preview_controls(preview, controls, scene, fullscreen=win)

        win.connect("key-press-event", key)
        win.show_all()

    def build_tabs(self):
        clear(self.tabs)
        for text, symbol in [("All wallpapers", None), ("Favorites", "heart"), ("My scenes", "layers")]:
            current = self.filter == text
            add(
                self.tabs,
                button(
                    text,
                    symbol,
                    lambda f=text: self.filter_by(f),
                    "tab active" if current else "tab",
                    color=WHITE if current else MUTED,
                    size=15,
                ),
            )
        self.tabs.show_all()

    def filter_by(self, value):
        self.filter = value
        self.build_tabs()
        self.build_cards()

    def search_change(self, field):
        self.query = field.get_text().casefold()
        self.build_cards()

    def sort(self):
        def choose(value):
            self.order = value
            self.build_cards()

        popup(
            self.sort_button,
            [
                (value, "check" if value == self.order else None, lambda s=value: choose(s))
                for value in ["Recent", "Name A–Z", "Animated first"]
            ],
        )

    def build_cards(self):
        clear(self.grid)
        self.tiles = []
        items = list(self.items.items())
        if self.order == "Name A–Z":
            items.sort(key=lambda item: item[1]["name"].casefold())
        elif self.order == "Animated first":
            items.sort(key=lambda item: scenes.motion(item[1]) == "still")
        for key, scene in items:
            favorite = key in self.prefs["favorites"]
            if (
                (self.filter == "Favorites" and not favorite)
                or (self.filter == "My scenes" and key in scenes.STARTERS)
                or self.query not in scene["name"].casefold()
            ):
                continue
            i = len(self.tiles)
            tile = Gtk.Overlay()
            tile.set_size_request(-1, self.tile_height)
            tile.add(Preview(scene, "tile", selected=key == self.selected))
            if key == self.selected:
                overlay(tile, style(icon("check", INK, 14), "selected-check"), START, START, 12)
            if favorite:
                overlay(tile, style(icon("heart", MINT, 15, True), "badge"), END, START, 11)
            if scenes.motion(scene) != "still":
                overlay(tile, style(icon("audio-lines", WHITE, 14), "badge"), START, END, 11)
            event = Gtk.EventBox()
            event.add(tile)
            event.set_above_child(True)
            event.set_tooltip_text(scene["name"])
            event.connect(
                "button-press-event", lambda _, e, k=key: self.select(k) if e.button == 1 else False
            )
            event.connect(
                "realize",
                lambda b: b.get_window().set_cursor(Gdk.Cursor.new_from_name(b.get_display(), "pointer")),
            )
            more = button("", "ellipsis", cls="flat tiny", tip="Wallpaper options", color=MUTED, size=19)
            more.connect("clicked", lambda b, k=key: self.options(k, b))
            caption = add(box(4), (label(scene["name"], "tile-title", truncate=True),), more)
            self.grid.attach(add(box(6, True), event, caption), i % self.columns, i // self.columns, 1, 1)
            self.tiles.append(tile)
        if not self.tiles:
            empty = label(
                "No matching wallpapers"
                if self.query
                else "Select the heart on a wallpaper to add it here."
                if self.filter == "Favorites"
                else "Create a scene or import a photo to start your collection.",
                "muted",
            )
            empty.set_halign(CENTER)
            self.grid.attach(margin(empty, 46), 0, 0, self.columns, 1)
        else:
            # Preserve equal widths even when a filter leaves one result.
            for column in range(len(self.tiles), self.columns):
                self.grid.attach(box(), column, 0, 1, 1)
        self.grid.show_all()

    def select(self, key):
        self.selected = key
        self.persist()
        self.build_hero()
        self.build_cards()
        self.library_scroll.get_vadjustment().set_value(0)
        return True

    def favorite(self, key):
        likes = self.prefs["favorites"]
        likes.remove(key) if key in likes else likes.append(key)
        self.persist()
        self.build_hero()
        self.build_cards()

    def options(self, key, anchor):
        def edit():
            self.selected = key
            self.open("Studio")

        def remove():
            if self.message("Delete this wallpaper?", self.items[key]["name"], "Delete"):
                player.update_active(key, None)
                scenes.scene_path(key).unlink()
                self.open("Library")

        opts = [
            ("Customize", "sliders-horizontal", edit),
            (
                "Unfavorite" if key in self.prefs["favorites"] else "Favorite",
                "heart",
                lambda: self.favorite(key),
            ),
            ("Apply wallpaper", "monitor", lambda: self.apply(key)),
            ("Export PNG", "download", lambda: self.export(self.items[key])),
        ]
        if key not in scenes.STARTERS:
            opts.append(("Delete", "trash-2", remove))
        popup(anchor, opts)

    def choose_file(self, title, patterns=None, name=None):
        action = Gtk.FileChooserAction.SAVE if name else Gtk.FileChooserAction.OPEN
        dialog = Gtk.FileChooserNative.new(title, self, action, "Save" if name else "Open", "Cancel")
        if name:
            dialog.set_current_name(name)
            dialog.set_do_overwrite_confirmation(True)
        if patterns:
            flt = Gtk.FileFilter()
            flt.set_name(title)
            for ext in patterns:
                flt.add_pattern("*." + ext)
                flt.add_pattern("*." + ext.upper())
            dialog.add_filter(flt)
        response = dialog.run()
        path = dialog.get_filename() if response == Gtk.ResponseType.ACCEPT else None
        dialog.destroy()
        return Path(path) if path else None

    def drop_model(self, widget, context, x, y, data, info, timestamp):
        uris = data.get_uris() or []
        local = Gio.File.new_for_uri(uris[0]).get_path() if len(uris) == 1 else None
        if not local or Path(local).suffix.lower() != ".glb":
            self.toast("Drop one local GLB wallpaper at a time")
            return
        self.import_file(Path(local))

    def import_file(self, path=None):
        if path is None:
            path = self.choose_file(
                "Wallpaper GLB, image, JSON or Python scene",
                ["glb", "png", "jpg", "jpeg", "webp", "json", "py"],
            )
        if not path:
            return
        try:
            if path.suffix.lower() == ".glb":
                scene = gltf.import_scene(path)
                if gltf.prepared(scene):
                    key = scenes.add_prepared(scene)
                    self.items = scenes.library()
                    self.filter = "My scenes"
                    self.build_tabs()
                    self.search.set_text("")
                    self.select(key)
                    self.toast("Wallpaper ready in My scenes")
                    return
            elif path.suffix.lower() == ".json":
                scene = scenes.validate(json.loads(path.read_text()))
            elif path.suffix.lower() == ".py":
                scene = scenes.program_scene(path.stem[:72], path.read_text())
            else:
                scene = scenes.photo_scene(path)
            self.open("Studio", scene)
        except (ValueError, OSError) as exc:
            self.message("Import failed", exc)

    def export(self, scene, seconds=0):
        path = self.choose_file("Export 1920 × 1080 PNG", name=scene["name"].replace("/", "-") + ".png")
        if path:
            try:
                Renderer(scene, 1920, 1080).png(path, seconds)
                self.toast("PNG exported")
            except (ValueError, OSError) as exc:
                self.message("Export failed", exc)

    def monitor_picker(self, key, screens):
        dialog = Gtk.Dialog(title="Apply wallpaper", transient_for=self, modal=True)
        dialog.set_resizable(False)

        def close():
            dialog.response(Gtk.ResponseType.CANCEL)

        header = add(
            margin(box(10), 18, 12),
            (label("Choose a monitor", "h2"),),
            button("", "x", close, "flat tiny close", "Cancel", MUTED),
        )
        titlebar = style(Gtk.EventBox(), "headingbar")
        titlebar.add(header)
        dialog.set_titlebar(titlebar)
        style(dialog.get_content_area(), "base")
        panel = margin(box(14, True), 18)
        panel.set_size_request(390, -1)
        dialog.get_content_area().add(panel)
        title = label(self.items[key]["name"], "h3 accent", truncate=True)
        add(panel, add(box(9), icon("monitor", MINT), (title,)))
        choices = box(7, True)

        def choice(number, title, subtitle):
            control = style(Gtk.Button(), "control monitor-choice")
            control.get_accessible().set_name(f"{title}, {subtitle}")
            badge = label(str(number), "monitor-number") if number else icon("layout-grid", MINT, 22)
            badge.set_size_request(44, 33)
            badge.set_valign(CENTER)
            if number:
                badge.set_xalign(0.5)
            text = add(box(3, True), label(title, "h3"), label(subtitle, "small muted", truncate=True))
            control.add(add(box(14), badge, (text,)))
            control.connect("clicked", lambda _: dialog.response(number))
            add(choices, control)

        for screen in screens:
            n = screen["number"]
            current = self.items.get(screen["id"], {}).get("name", "Windows background")
            name = f"Monitor {n}" + ("  ·  Primary" if screen["primary"] else "")
            choice(n, name, f"{screen['width']} × {screen['height']}   ·   {current}")
        choice(0, "All monitors", "Use the same scene on every display")
        if len(screens) > 4:
            scroller = scroll(choices)
            scroller.set_size_request(-1, 320)
            add(panel, scroller)
        else:
            add(panel, choices)
        from .windows_player import identify

        add(
            panel,
            add(
                box(10),
                button("Identify", "scan", identify, "flat", "Show a number on each monitor"),
                (box(),),
                button("Cancel", None, close),
            ),
        )
        dialog.show_all()
        response = dialog.run()
        dialog.destroy()
        return response

    def apply(self, key):
        try:
            monitor = None
            if os.name == "nt":
                screens = player.control().get("monitors", [])
                if len(screens) > 1:
                    result = self.monitor_picker(key, screens)
                    if result < 0:
                        return
                    monitor = result or None
            player.control("apply", key, monitor)
            self.status_button.show()
            target = f" on monitor {monitor}" if monitor else ""
            hint = "Close to tray" if os.name == "nt" else "Manage playback in Desktop"
            self.toast(f"Wallpaper applied{target} · {hint}")
        except (ValueError, OSError) as exc:
            self.message("Could not start playback", exc)

    def playback_controls(self, pop, content, state):
        screens = state.get("monitors", [])
        multiple = len(screens) > 1

        def send(cmd, monitor=None):
            try:
                updated = player.control(cmd, monitor=monitor)
                self.status_button.set_visible(updated["state"] != "stopped")
            except (ValueError, OSError) as exc:
                self.message("Playback failed", exc)
            pop.popdown()

        add(content, box(cls="divider"))
        if multiple:
            rows = box(10, True)
            for screen in screens:
                n = screen["number"]
                text = f"Monitor {n}" + ("  ·  Primary" if screen["primary"] else "")
                who = self.items.get(screen["id"], {}).get("name", "Windows background")
                if screen["state"] == "paused":
                    who = "Paused · " + who
                elif screen["state"] == "hidden":
                    who = "Covered · " + who
                row = add(
                    box(7),
                    (add(box(3, True), label(text, "h3"), label(who, "small muted", truncate=True)),),
                )
                if screen["id"]:
                    cmd = "resume" if screen["state"] == "paused" else "pause"
                    add(
                        row,
                        button(
                            "",
                            "play" if cmd == "resume" else "pause",
                            lambda c=cmd, i=n: send(c, i),
                            "tiny",
                            f"{cmd.capitalize()} monitor {n}",
                        ),
                        button("", "circle-stop", lambda i=n: send("stop", i), "tiny", f"Stop monitor {n}"),
                    )
                add(rows, row)
            if len(screens) > 3:
                viewport = scroll(rows)
                viewport.set_size_request(-1, 145)
                add(content, viewport)
            else:
                add(content, rows)
        elif state["id"]:
            who = self.items.get(state["id"], {}).get("name", state["id"])
            add(
                content,
                label(who, "h3", truncate=True),
                label(
                    "Paused while covered" if state["state"] == "hidden" else state["state"].capitalize(),
                    "small accent",
                ),
            )
        else:
            add(content, label("Desktop playback is off.", "small muted"))
        if state["state"] != "stopped":
            paused = state["state"] == "paused"
            suffix = " all" if multiple else ""
            add(
                content,
                add(
                    box(10),
                    (
                        button(
                            ("Resume" if paused else "Pause") + suffix,
                            "play" if paused else "pause",
                            lambda: send("resume" if paused else "pause"),
                        ),
                    ),
                    button("Stop" + suffix, "circle-stop", lambda: send("stop")),
                ),
            )

    def settings(self):
        pop = Gtk.Popover.new(self.settings_button)
        content = margin(box(16, True), 18)
        content.set_size_request(285, -1)
        pop.add(content)

        def configure(key, value):
            self.prefs[key] = value
            self.persist()
            player.control("configure")
            preview = (
                self.studio.preview if self.studio else self.preview if self.page == "Library" else None
            )
            if preview:
                preview.fps = self.prefs["fps"]
                preview.schedule()

        rates = Gtk.ComboBoxText()
        for n in (10, 15, 20, 24, 30, 45, 60):
            rates.append(str(n), f"{n} FPS")
        rates.set_active_id(str(self.prefs["fps"]))
        rates.connect("changed", lambda field: configure("fps", int(field.get_active_id())))
        switch = Gtk.Switch(active=self.prefs["auto_pause"], valign=CENTER)
        switch.connect("notify::active", lambda w, _: configure("auto_pause", w.get_active()))
        add(
            content,
            label("Playback", "h2"),
            add(box(12), (label("Frame limit"),), rates),
            add(box(12), (label("Pause for maximized or fullscreen apps", "small", wrap=True),), switch),
        )
        self.playback_controls(pop, content, player.control())
        add(content, label(f"Atmos {__version__}", "small muted"))
        if os.name == "nt":

            def create_shortcut():
                import ctypes

                pop.popdown()
                desktop = ctypes.CDLL(str(scenes.ROOT / "runtime/bin/atmos-desktop.dll"))
                desktop.shortcut.argtypes = [ctypes.c_wchar_p]
                result = desktop.shortcut(str(scenes.ROOT / "Atmos.exe"))
                if result == 1:
                    self.toast("Atmos shortcut added to your desktop")
                elif result == 2:
                    self.toast("Atmos.lnk already exists on your desktop")
                else:
                    self.message("Could not create shortcut", "Create a shortcut to Atmos.exe in Explorer.")

            add(content, box(cls="divider"), button("Create desktop shortcut", "monitor", create_shortcut))
        pop.connect("closed", lambda *_: GLib.idle_add(pop.destroy))
        pop.show_all()
        pop.popup()


def run(model_path=None):
    if not Gdk.Display.get_default():
        raise ValueError(
            "Open Atmos in a graphical desktop session, or use atmos --help for headless tools."
        )
    load_font()
    GLib.set_application_name("Atmos")
    Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
    css = Gtk.CssProvider()
    css.load_from_path(str(scenes.ASSETS / "style.css"))
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    app = App()
    if model_path:
        app.import_file(model_path)
    app.show_all()
    if os.name == "nt":
        from .windows_player import native

        native().mark_editor()
    Gtk.main()
