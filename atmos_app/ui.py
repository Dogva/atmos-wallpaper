"""Atmos's native library and desktop controls."""

import json
import os
import threading
import time
from pathlib import Path

from gi.repository import Gio

from . import __version__, gltf, player, scenes, updates
from .render import Renderer, load_font
from .widgets import (
    CYAN,
    INK,
    MUTED,
    SUN,
    WHITE,
    Gdk,
    GdkPixbuf,
    GLib,
    Gtk,
    Preview,
    WindTrace,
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
    popover,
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
        self.set_icon_list(
            [
                GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_path, size, size, True)
                for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)
            ]
        )
        self.prefs = scenes.settings()
        self.update_busy = False
        self.update_message = ""
        self.update_panel = None
        self.available = self.prefs.get("update_version")
        try:
            if self.available and not updates.newer(self.available):
                self.available = None
        except updates.UpdateError:
            self.available = None
        self.selected = self.prefs["selected"]
        self.items = scenes.library()
        self.query, self.filter, self.order = "", "All wallpapers", "Recent"
        self.page, self.studio = "", None
        self.gallery_split = None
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
                self.build_cards()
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
        if self.page == "Library":
            self.gallery_split = self.panes.get_position()
        self.page = page
        self.studio = None
        self.items = scenes.library()
        if self.selected not in self.items:
            self.selected = next(iter(scenes.STARTERS))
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
        row = margin(box(5), 19, 0)
        row.set_size_request(-1, 56)
        row.set_valign(CENTER)
        self.header.add(row)
        logo = Gtk.Image.new_from_pixbuf(
            GdkPixbuf.Pixbuf.new_from_file_at_scale(str(scenes.ASSETS / "atmos.svg"), 33, 33, True)
        )
        name = label("Atmos", "brand")
        name.set_margin_end(25)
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
                color=CYAN if current else MUTED,
            )
            add(row, b)
        add(row, (box(),))
        self.status_button = button("", "monitor", self.settings, "flat", "Desktop playback", SUN)
        self.status_button.set_no_show_all(True)
        self.status_button.get_child().show_all()
        self.status_button.set_visible(player.control()["state"] != "stopped")
        self.settings_button = button("", "settings", self.settings, "flat", "Settings", MUTED, 19)
        self.update_button = button("", "download", self.settings, "flat", "Update available", SUN, 19)
        self.update_button.set_no_show_all(True)
        self.update_button.get_child().show_all()
        self.update_button.set_visible(bool(self.available))
        divider = margin(box(cls="divider"), 7, 17)
        controls = [
            self.status_button,
            button(
                "Import", "upload", self.import_file, "flat", "Choose a file or drop a GLB into the Library"
            )
            if self.page == "Library"
            else None,
            button("New scene", "plus", self.new, tip="New scene (Ctrl+N)"),
            self.update_button,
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
            if b and b != divider:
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
        rail = margin(box(13, True), 18, 20)
        self.count = label("", "count")
        self.sort_button = button("", "arrow-down-wide-narrow", self.sort, "flat tiny", "Sort library")
        title = add(box(9), label("Wallpapers", "h1"), self.count, (box(),), self.sort_button)
        self.tabs = box(4, cls="switcher")
        self.build_tabs()
        self.search = entry(self.query, "Find a wallpaper", "search")
        self.search.set_width_chars(12)
        self.search.set_icon_from_pixbuf(Gtk.EntryIconPosition.PRIMARY, icon_data("search", MUTED, 16))
        self.search.connect("changed", self.search_change)
        self.search.set_tooltip_text("Search wallpapers (Ctrl+F)")
        self.grid = Gtk.Grid(column_spacing=14, row_spacing=14, column_homogeneous=True)
        self.library_scroll = scroll(self.grid)
        self.library_scroll.set_min_content_width(264)
        add(rail, title, self.search, self.tabs, (self.library_scroll,))
        self.hero = margin(box(16, True), 30, 24)
        self.hero.set_size_request(528, -1)
        self.panes = panes = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        panes.pack1(add(box(cls="rail"), (rail,)), resize=False, shrink=False)
        panes.pack2(self.hero, resize=True, shrink=False)
        panes.set_position(self.gallery_split or min(420, round(self.get_size().width * 0.34)))
        panes.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        panes.drag_dest_add_uri_targets()
        panes.connect("drag-data-received", self.drop_model)
        add(self.content, (panes,))
        self.build_hero()
        self.columns, self.tile_height = 2, 106
        self.gallery_width = 0
        self.build_cards()
        self.grid.connect("size-allocate", self.layout)

    def layout(self, grid, allocation):
        if self.grid == grid and self.gallery_width != allocation.width:
            self.gallery_width = allocation.width
            GLib.idle_add(self.resize_library, grid, allocation.width)

    def resize_library(self, grid, width):
        # GTK can discard size requests made inside a size-allocate callback.
        if self.page != "Library" or self.grid != grid or self.gallery_width != width:
            return
        columns = max(1, min(6, (width + 14) // 166))
        self.tile_height = round((width - (columns - 1) * 14) / columns * 9 / 16)
        if self.columns != columns:
            self.columns = columns
            self.build_cards()
        else:
            for tile in self.tiles:
                tile.set_size_request(-1, self.tile_height)

    def build_hero(self, keep_time=False):
        if keep_time:
            prior = self.preview
            renderer = prior.renderer
        clear(self.hero)
        scene = self.items[self.selected]
        rate = scenes.motion(scene)
        self.preview = Preview(scene, fps=scenes.frame_limit(self.prefs))
        if keep_time:
            self.preview.renderer = renderer
            self.preview.clock.frozen = prior.elapsed()
            self.preview.paused = prior.paused

        world = any(l["type"] == "world" for l in scene["layers"])
        landscape = next((l for l in scene["layers"] if l["type"] == "landscape"), None)
        kind = (
            "3D environment"
            if world
            else "Landscape"
            if landscape
            else ("Photo" if "image" in scene["background"] else "Scene")
        )
        count = len(scene["layers"])
        detail = f"{count} layer" + ("" if count == 1 else "s")
        if landscape and count == 1:
            detail = f"{len(scenes.LANDSCAPES[landscape['image']])} effects"
        origin = "Included" if self.selected in scenes.STARTERS else "My scenes"
        meta = add(
            box(8),
            icon("mountain" if landscape else "layers", CYAN, 15),
            label(kind, "metatext"),
            label("·", "muted"),
            label(detail, "metatext"),
            label("·", "muted"),
            label(origin, "metatext"),
        )
        name = label(scene["name"], "headline", truncate=True)
        name.set_tooltip_text(scene["name"])
        star = self.selected in self.prefs["favorites"]
        favorite = button(
            "",
            "heart",
            lambda: self.favorite(self.selected),
            "flat",
            "Remove from favorites" if star else "Add to favorites",
            SUN if star else WHITE,
            20,
            star,
        )
        apply = button("Apply wallpaper", "monitor", lambda: self.apply(self.selected), "primary big")
        favorite.set_valign(CENTER)
        apply.set_valign(CENTER)
        heading = add(box(12), (add(box(6, True), name, meta),), favorite, apply)

        # Keep every pixel visible, including the edges of camera projections.
        frame = Gtk.AspectFrame(
            ratio=scene.get("aspect", 16 / 9), obey_child=False, shadow_type=Gtk.ShadowType.NONE
        )
        frame.add(self.preview)
        self.live = label("STILL" if rate == "still" else "LIVE PREVIEW", "overline")
        if self.preview.paused and rate != "still":
            self.live.set_text("PAUSED")
        self.hero_tools = box(5)
        self.preview_controls(self.preview, self.hero_tools, scene, True)
        effects = None
        if scene["layers"]:
            effects = button("3D effects" if world else "Effects", "layers")
            effects.connect("clicked", self.quick_controls)
        transport = add(
            box(9),
            self.hero_tools,
            margin(box(cls="divider"), 6, 9),
            self.live,
            (box(),),
            effects,
            button("Customize", "sliders-horizontal", lambda: self.open("Studio")),
        )
        add(self.hero, heading, (frame,), transport)
        if rate == "animated" and (world or landscape or "weather" in scene):
            params = scene.get("weather", {})
            wind = params.get("wind", scenes.WEATHER["wind"]["default"])
            gusts = params.get("gusts", scenes.WEATHER["gusts"]["default"])
            info = add(
                box(6, True),
                add(box(7), icon("wind", CYAN, 17), label("Scene wind", "h3")),
                label(f"Base {wind:+.2f}   ·   Gusts {gusts:.2f}", "muted small"),
            )
            info.set_valign(CENTER)
            add(self.hero, box(cls="divider"), add(box(24), info, (WindTrace(self.preview),)))
        self.hero.show_all()

    def preview_controls(self, preview, holder, scene, hero=False, fullscreen=None):
        clear(holder)

        def toggle():
            preview.toggle()
            if hero:
                self.live.set_text("PAUSED" if preview.paused else "LIVE PREVIEW")
            self.preview_controls(preview, holder, scene, hero, fullscreen)
            holder.get_children()[0].grab_focus()

        cls = "glass" if fullscreen else "flat"
        if scenes.motion(scene) != "still":
            add(
                holder,
                button(
                    "",
                    "play" if preview.paused else "pause",
                    toggle,
                    "transport" if hero else cls,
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
        pop = popover(anchor)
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

        changed = False

        def update(switch, _, index):
            nonlocal changed
            self.selected = player.toggle(self.selected, str(index), switch.get_active())["id"]
            self.items = scenes.library()
            self.persist()
            self.preview.scene = self.items[self.selected]
            self.preview.refresh()
            changed = True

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

        def refresh():
            if changed and self.page == "Library" and anchor.get_mapped():
                self.build_hero(keep_time=True)
                self.build_cards()

        pop.connect("closed", lambda _: GLib.idle_add(refresh))
        pop.show_all()
        pop.popup()

    def fullscreen_preview(self, scene):
        previous = self.studio.preview if self.studio else self.preview
        previous.clock.stop()
        win = Gtk.Window(transient_for=self, modal=True)
        win.set_decorated(False)
        win.fullscreen()
        stage = Gtk.Overlay()
        win.add(stage)
        preview = Preview(scene, "fullscreen", scenes.frame_limit(self.prefs))
        preview.clock.frozen = previous.elapsed()
        preview.paused = previous.paused

        def restore(*_):
            previous.clock.frozen = preview.elapsed()
            previous.schedule()

        win.connect("destroy", restore)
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
        for text in ["All wallpapers", "Favorites", "My scenes"]:
            current = self.filter == text
            add(
                self.tabs,
                button(
                    "All" if text == "All wallpapers" else text,
                    None,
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
        self.cards = {}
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
            picture = Preview(scene, "tile", selected=key == self.selected)
            tile.add(picture)
            check = style(icon("check", INK, 13), "selected-check")
            check.set_no_show_all(True)
            check.set_visible(key == self.selected)
            overlay(tile, check, START, START, 8)
            heart = style(icon("heart", SUN, 14, True), "badge")
            heart.set_no_show_all(True)
            heart.set_visible(favorite)
            overlay(tile, heart, END, START, 7)
            event = style(Gtk.Button(), "artwork")
            event.add(tile)
            event.set_tooltip_text(scene["name"])
            event.get_accessible().set_name(scene["name"])
            event.connect("clicked", lambda _, k=key: self.select(k))
            self.cards[key] = picture, check, heart
            more = button("", "ellipsis", cls="flat tiny", tip="Wallpaper options", color=MUTED, size=19)
            more.connect("clicked", lambda b, k=key: self.options(k, b))
            caption = add(box(4), (label(scene["name"], "tile-title", truncate=True),), more)
            self.grid.attach(add(box(1, True), event, caption), i % self.columns, i // self.columns, 1, 1)
            self.tiles.append(tile)
        self.count.set_text(str(len(self.tiles)))
        if not self.tiles:
            empty = label(
                "No matching wallpapers"
                if self.query
                else "Select the heart on a wallpaper to add it here."
                if self.filter == "Favorites"
                else "Create a scene or import a photo to start your collection.",
                "muted",
                wrap=True,
            )
            empty.set_halign(CENTER)
            empty.set_max_width_chars(24)
            self.grid.attach(margin(empty, 12), 0, 0, self.columns, 1)
        else:
            # Preserve equal widths even when a filter leaves one result.
            for column in range(len(self.tiles), self.columns):
                self.grid.attach(box(), column, 0, 1, 1)
        self.grid.show_all()

    def select(self, key):
        self.selected = key
        self.persist()
        self.build_hero()
        # Leave the gallery and its cached surfaces, focus and scroll position intact.
        for card_key, (picture, check, _) in self.cards.items():
            selected = card_key == key
            if picture.selected != selected:
                picture.selected = selected
                check.set_visible(selected)
                picture.queue_draw()
        return True

    def favorite(self, key):
        likes = self.prefs["favorites"]
        likes.remove(key) if key in likes else likes.append(key)
        self.persist()
        if self.selected == key:
            self.build_hero(keep_time=True)
        if self.filter == "Favorites":
            self.build_cards()
        elif key in self.cards:
            self.cards[key][2].set_visible(key in likes)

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
                    self.build_cards()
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
        add(panel, add(box(9), icon("monitor", CYAN), (title,)))
        choices = box(7, True)

        def choice(number, title, subtitle):
            control = style(Gtk.Button(), "control monitor-choice")
            control.get_accessible().set_name(f"{title}, {subtitle}")
            badge = label(str(number), "monitor-number") if number else icon("layout-grid", CYAN, 22)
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
            hint = "Close to tray" if os.name == "nt" else "Manage playback in Settings"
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

    def auto_check(self):
        if updates.due(self.prefs, int(time.time())):
            self.check_updates()
        return True

    def check_updates(self, install=False):
        if self.update_busy:
            return
        requested = self.available if install else None
        self.update_busy = True
        self.update_message = "Downloading and verifying…" if requested else "Checking GitHub…"
        self.refresh_updates()

        def finished(version, error):
            self.update_busy = False
            self.prefs["updates_checked"] = int(time.time())
            if error:
                self.update_message = error
            else:
                self.available = self.prefs["update_version"] = version
                if requested:
                    self.update_message = "Installed. Restart Atmos to use the update."
                elif version:
                    self.update_message = ""
                    self.toast(f"Atmos {version} is available in Settings")
                else:
                    self.update_message = "You're up to date."
            self.refresh_updates()
            try:
                self.persist()
            except OSError:
                self.toast("Could not save update preferences.")

        def worker():
            try:
                if requested:
                    updates.install(requested)
                    version = None
                else:
                    version, _ = updates.latest()
                GLib.idle_add(finished, version, None)
            except updates.UpdateError as exc:
                GLib.idle_add(finished, None, str(exc))
            except (OSError, ValueError, TypeError, AttributeError):
                GLib.idle_add(finished, None, "Update failed. See the release notes.")

        threading.Thread(target=worker, daemon=True).start()

    def refresh_updates(self):
        self.update_button.set_visible(bool(self.available))
        if self.update_panel is None:
            return
        status, check, install = self.update_panel
        message = self.update_message
        if not message and self.available:
            message = f"Atmos {self.available} is available."
        status.set_text(message)
        status.set_visible(bool(message))
        check.set_sensitive(not self.update_busy)
        install.set_visible(bool(self.available) and os.name != "nt")
        install.set_sensitive(not self.update_busy)

    def settings(self):
        pop = popover(self.settings_button)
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
                preview.fps = scenes.frame_limit(self.prefs)
                preview.schedule()

        rates = Gtk.ComboBoxText()
        rate_handler = rates.connect("changed", lambda field: configure("fps", int(field.get_active_id())))

        def show_rates():
            with rates.handler_block(rate_handler):
                rates.remove_all()
                for n in (10, 15, 20, 24, 30, 45, 60):
                    if n <= 15 or not self.prefs["low_impact"]:
                        rates.append(str(n), f"{n} FPS")
                rates.set_active_id(str(scenes.frame_limit(self.prefs)))

        def change_limit(widget, _):
            configure("low_impact", widget.get_active())
            show_rates()

        show_rates()
        low = Gtk.Switch(active=self.prefs["low_impact"], valign=CENTER)
        low.connect("notify::active", change_limit)
        switch = Gtk.Switch(active=self.prefs["auto_pause"], valign=CENTER)
        switch.connect("notify::active", lambda w, _: configure("auto_pause", w.get_active()))
        add(
            content,
            label("Playback", "h2"),
            add(box(12), (label("Low impact"),), low),
            label("Limits motion to 1080p and 15 FPS, or 10 FPS on battery.", "small muted", wrap=True),
            add(box(12), (label("Frame limit"),), rates),
            add(box(12), (label("Save power behind other apps", "small", wrap=True),), switch),
            label("Limits motion to 10 FPS behind an app and pauses when covered.", "small muted", wrap=True),
        )
        self.playback_controls(pop, content, player.control())
        auto = Gtk.Switch(active=self.prefs.get("auto_updates", True), valign=CENTER)

        def automatic(widget, _):
            self.prefs["auto_updates"] = widget.get_active()
            self.persist()
            self.auto_check()

        auto.connect("notify::active", automatic)
        status = label("", "small muted", wrap=True)
        status.set_max_width_chars(32)
        check = button("Check for updates", action=self.check_updates)
        install = button("Download and install", "download", lambda: self.check_updates(True), "primary")
        notes = button(
            "Release notes",
            action=lambda: Gtk.show_uri_on_window(self, updates.RELEASES + "/latest", Gdk.CURRENT_TIME),
            cls="flat tiny",
        )
        add(
            content,
            box(cls="divider"),
            add(box(10), (label(f"Atmos {__version__}", "h3"),), notes),
            add(box(10), (label("Check GitHub daily"),), auto),
            status,
            check,
            install,
        )
        panel = self.update_panel = (status, check, install)

        def closed(*_):
            if self.update_panel is panel:
                self.update_panel = None

        pop.connect("destroy", closed)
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
        pop.show_all()
        self.refresh_updates()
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
    app.auto_check()
    daily = GLib.timeout_add_seconds(3600, app.auto_check)
    app.connect("destroy", lambda *_: GLib.source_remove(daily))
    if model_path:
        app.import_file(model_path)
    app.show_all()
    if os.name == "nt":
        from .windows_player import native

        native().mark_editor()
    Gtk.main()
