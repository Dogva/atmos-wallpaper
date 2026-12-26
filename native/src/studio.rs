use crate::{
    commands::{fields, save_live},
    library::*,
    model::MODES,
    monitor::{target_status, PRIMARY},
    pacing,
    player::*,
    renderer::Renderer,
    startup::Startup,
    updates::desktop::{Updates, RELEASES},
};
use anyhow::{Context as _, Result};
use eframe::{
    egui::{self as e, vec2, Color32 as Color, RichText as Text, Ui},
    glow,
};
use serde_json::{json, Value as V};
use std::{
    borrow::Cow,
    collections::HashMap,
    path::{Path, PathBuf},
    time::{Duration, Instant, SystemTime},
};

const DEFAULT_SCENE: &str = "last-train";
const CYAN: Color = Color::from_rgb(118, 222, 239);
const SUN: Color = Color::from_rgb(255, 190, 133);
const MUTED: Color = Color::from_rgb(172, 182, 205);
const EDGE: Color = Color::from_rgb(41, 49, 71);
const SURFACE: Color = Color::from_rgb(18, 22, 35);
const BASE: Color = Color::from_rgb(11, 14, 23);
const SELECTED: Color = Color::from_rgb(27, 52, 68);

// The trace shows six seconds of history and the gusts ahead. It runs on the
// preview's clock so it follows pause, speed changes and timeline scrubbing.
fn wind_trace(ui: &mut Ui, scene: &V, seconds: f64) {
    let wind = Wind::new(scene);
    let start = (seconds - 6.).max(0.);
    let (rect, response) =
        ui.allocate_exact_size(vec2(ui.available_width(), 62.), e::Sense::hover());
    response.on_hover_text("Scene wind over 24 seconds. The marker shows the current wind.");
    let p = ui.painter();
    let plot = e::Rect::from_min_max(rect.min + vec2(106., 0.), rect.max - vec2(5., 0.));
    p.text(
        rect.left_center() - vec2(0., 11.),
        e::Align2::LEFT_CENTER,
        "Scene wind",
        e::FontId::proportional(14.),
        Color::WHITE,
    );
    p.text(
        rect.left_center() + vec2(0., 11.),
        e::Align2::LEFT_CENTER,
        format!("{:+.2}", wind.velocity(seconds)),
        e::FontId::monospace(13.),
        CYAN,
    );
    for i in 0..=12 {
        let x = plot.left() + plot.width() * i as f32 / 12.;
        p.vline(x, plot.top() + 6. ..=plot.bottom() - 6., (1., EDGE));
    }
    p.hline(plot.x_range(), plot.center().y, (1., EDGE));
    let point = |t| {
        e::pos2(
            plot.left() + plot.width() * ((t - start) / 24.) as f32,
            plot.center().y - plot.height() * wind.velocity(t) / 5.3,
        )
    };
    let mut points = Vec::with_capacity(145);
    let mut fill = e::Mesh::default();
    for i in 0..=144 {
        let pt = point(start + i as f64 / 6.);
        points.push(pt);
        fill.colored_vertex(pt, Color::from_rgba_unmultiplied(112, 192, 252, 54));
        fill.colored_vertex(e::pos2(pt.x, plot.bottom()), Color::TRANSPARENT);
        let v = i * 2;
        if i != 0 {
            fill.add_triangle(v - 2, v - 1, v);
            fill.add_triangle(v, v - 1, v + 1);
        }
    }
    p.add(fill);
    p.add(e::Shape::line(points, (1.8, CYAN)));
    let marker = point(seconds);
    p.vline(marker.x, plot.y_range(), (1., SUN.gamma_multiply(0.6)));
    p.circle_filled(marker, 4., SUN);
}

fn landscape_title(field: &str) -> String {
    match field {
        "lights" => "Lights".into(),
        "water" => "Water".into(),
        _ => title(field),
    }
}

fn caption(ui: &mut Ui, t: &str) {
    ui.add_space(6.);
    ui.label(Text::new(t.to_uppercase()).size(11.).strong().color(MUTED));
    ui.add_space(3.);
}
fn primary(ui: &mut Ui, t: &str) -> bool {
    ui.add(
        e::Button::new(Text::new(t).strong().color(BASE))
            .fill(SUN)
            .min_size(vec2(116., 36.)),
    )
    .clicked()
}
fn title(k: &str) -> String {
    match k {
        "lights" => "Headlights".into(),
        "fireflies" => "Lamp moths".into(),
        "water" => "Wet reflections".into(),
        "twinkle" => "City windows".into(),
        "idle" => "Engine idle".into(),
        "density" => "Rain density".into(),
        "fog" => "Mist".into(),
        "opacity" => "Opacity".into(),
        "world" => "3D environment".into(),
        _ => {
            let mut k = k.replace('_', " ");
            if let Some(c) = k.get_mut(0..1) {
                c.make_ascii_uppercase()
            }
            k
        }
    }
}
fn toggle(ui: &mut Ui, v: &mut V, k: &str, name: &str) {
    let active = on(v, k);
    if switch_clicked(ui, name, active) {
        v[k] = json!(!active);
    }
}
fn switch_clicked(ui: &mut Ui, name: &str, active: bool) -> bool {
    let (rect, r) = ui.allocate_exact_size(vec2(ui.available_width(), 26.), e::Sense::click());
    let p = ui.painter().clone();
    let c = rect.right_center() - vec2(18., 0.);
    p.text(
        rect.left_center(),
        e::Align2::LEFT_CENTER,
        name,
        e::FontId::proportional(14.),
        if active { Color::WHITE } else { MUTED },
    );
    p.rect_filled(
        e::Rect::from_center_size(c, vec2(35., 19.)),
        10,
        if active {
            CYAN
        } else {
            Color::from_rgb(62, 69, 82)
        },
    );
    p.circle_filled(
        c + vec2(if active { 8. } else { -8. }, 0.),
        7.,
        if active { BASE } else { MUTED },
    );
    if r.has_focus() {
        p.rect_stroke(rect, 4, (1., CYAN), e::StrokeKind::Inside);
    }
    r.on_hover_cursor(e::CursorIcon::PointingHand).clicked()
}
fn tint(ui: &mut Ui, v: &mut V) {
    let rgb = v
        .as_str()
        .and_then(|s| s.strip_prefix('#'))
        .and_then(|s| u32::from_str_radix(s, 16).ok())
        .unwrap_or(0xffffff);
    let mut c = [(rgb >> 16) as u8, (rgb >> 8) as u8, rgb as u8];
    if ui.color_edit_button_srgb(&mut c).changed() {
        *v = json!(format!("#{:02x}{:02x}{:02x}", c[0], c[1], c[2]))
    }
}
fn parameter(ui: &mut Ui, v: &mut V, k: &str, spec: &V) {
    let name = title(k);
    ui.push_id(k, |ui| {
        if spec["type"] == "boolean" {
            let mut b = v[k]
                .as_bool()
                .or(spec["default"].as_bool())
                .unwrap_or(false);
            if ui.checkbox(&mut b, &name).changed() {
                v[k] = json!(b)
            }
        } else if matches!(k, "color" | "shadow") {
            ui.horizontal(|ui| {
                ui.label(&name);
                if v[k].is_null() {
                    let mut color = spec["default"].clone();
                    tint(ui, &mut color);
                    if color != spec["default"] {
                        v[k] = color
                    }
                } else {
                    tint(ui, &mut v[k])
                }
            });
        } else if matches!(k, "text" | "label") {
            let mut text = v[k]
                .as_str()
                .or(spec["default"].as_str())
                .unwrap_or("")
                .to_owned();
            if ui
                .add(
                    e::TextEdit::singleline(&mut text)
                        .hint_text(name)
                        .char_limit(if k == "text" { 160 } else { 48 }),
                )
                .changed()
            {
                v[k] = json!(text)
            }
        } else if let Some(items) = spec["enum"].as_array() {
            e::ComboBox::from_label(name)
                .selected_text(
                    v[k].as_str()
                        .or(spec["default"].as_str())
                        .unwrap_or("Choose"),
                )
                .show_ui(ui, |ui| {
                    for item in items {
                        if ui
                            .selectable_label(v[k] == *item, item.as_str().unwrap())
                            .clicked()
                        {
                            v[k] = item.clone()
                        }
                    }
                });
        } else if let (Some(min), Some(max)) = (spec["minimum"].as_f64(), spec["maximum"].as_f64())
        {
            let mut x = v[k].as_f64().or(spec["default"].as_f64()).unwrap_or(min);
            let integer = spec["type"] == "integer";
            let places = if integer { 0 } else { 2 };
            ui.horizontal(|ui| {
                ui.label(&name);
                ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                    if ui
                        .add(
                            e::DragValue::new(&mut x)
                                .range(min..=max)
                                .speed(if integer { 1. } else { 0.01 })
                                .fixed_decimals(places),
                        )
                        .changed()
                    {
                        v[k] = if integer {
                            json!(x.round() as i64)
                        } else {
                            json!(x)
                        }
                    }
                    if ui
                        .small_button("↺")
                        .on_hover_text("Restore default")
                        .clicked()
                    {
                        v[k] = spec["default"].clone();
                    }
                });
            });
            if k == "seed" {
                return;
            }
            ui.spacing_mut().slider_width = ui.available_width();
            if ui
                .add(
                    e::Slider::new(&mut x, min..=max)
                        .fixed_decimals(places)
                        .show_value(false),
                )
                .changed()
            {
                v[k] = if integer {
                    json!(x.round() as i64)
                } else {
                    json!(x)
                }
            }
        }
    });
}
fn choose() -> Option<PathBuf> {
    rfd::FileDialog::new()
        .add_filter("Wallpapers", &["glb", "png", "jpg", "jpeg", "webp", "json"])
        .pick_file()
}

// egui 0.31 subtracts a predicted frame from every delayed request. Our
// deadlines already include render time. Compensate so capped previews don't
// keep repainting the entire UI one refresh early, especially above 60 Hz.
fn repaint_at(ctx: &e::Context, deadline: Instant) {
    let predicted = ctx.input(|i| Duration::from_secs_f32(i.predicted_dt));
    ctx.request_repaint_after(deadline.saturating_duration_since(Instant::now()) + predicted);
}

fn library_modified() -> Option<SystemTime> {
    std::fs::metadata(home().join("scenes"))
        .ok()?
        .modified()
        .ok()
}

struct Studio {
    logo: e::TextureHandle,
    items: Vec<(String, V)>,
    library_modified: Option<SystemTime>,
    id: String,
    s: V,
    initial: V,
    idx: usize,
    edit: bool,
    search: String,
    prefs: V,
    updates: Updates,
    renderer: Option<Renderer>,
    texture: Option<(e::TextureId, u32)>,
    last: V,
    t: f64,
    playing: bool,
    focused: bool,
    schedule: Option<pacing::Schedule>,
    rate: f64,
    undo: Vec<V>,
    redo: Vec<V>,
    group: bool,
    grid: bool,
    solo: bool,
    original: bool,
    full: bool,
    note: String,
    until: Instant,
    err: String,
    monitor: Option<String>,
    status: V,
    next_status: Instant,
    section: usize,
    dialog: bool,
    startup: Startup,
    startup_error: Option<String>,
    code: Option<String>,
    pending: Option<String>,
    closing: bool,
    allow_close: bool,
    thumbs: HashMap<String, e::TextureHandle>,
    favorite_only: bool,
}
impl Studio {
    fn new(path: Option<PathBuf>, logo: e::TextureHandle) -> Self {
        let prefs = settings();
        let now = Instant::now();
        let mut app = Self {
            logo,
            library_modified: library_modified(),
            items: list(),
            id: String::new(),
            s: V::Null,
            initial: V::Null,
            idx: 0,
            edit: false,
            search: String::new(),
            updates: Updates::new(&prefs),
            prefs,
            renderer: None,
            texture: None,
            last: V::Null,
            t: 0.,
            playing: true,
            focused: false,
            schedule: None,
            rate: 1.,
            undo: vec![],
            redo: vec![],
            group: false,
            grid: false,
            solo: false,
            original: false,
            full: false,
            note: String::new(),
            until: now,
            err: String::new(),
            monitor: Some(PRIMARY.into()),
            status: V::Null,
            next_status: now,
            section: 0,
            dialog: false,
            startup: Startup::Off,
            startup_error: None,
            code: None,
            pending: None,
            closing: false,
            allow_close: false,
            thumbs: HashMap::new(),
            favorite_only: false,
        };
        let id = app.prefs["selected"]
            .as_str()
            .unwrap_or(DEFAULT_SCENE)
            .to_owned();
        app.select(&id);
        if let Some(p) = path {
            app.import(&p)
        }
        app
    }
    fn msg(&mut self, text: impl Into<String>) {
        self.note = text.into();
        self.until = Instant::now() + Duration::from_secs(5)
    }
    fn select(&mut self, id: &str) {
        if self.s != self.initial {
            self.pending = Some(id.into());
            return;
        }
        (self.id, self.s) = self
            .items
            .iter()
            .find(|(k, _)| k == id)
            .cloned()
            .unwrap_or_else(|| (DEFAULT_SCENE.into(), START[DEFAULT_SCENE].clone()));
        self.initial = self.s.clone();
        self.idx = layers(&self.s).len().saturating_sub(1);
        self.undo.clear();
        self.redo.clear();
        self.renderer = None;
        self.err.clear();
        self.last = V::Null;
        self.schedule = None;
        self.t = 0.;
        self.solo = false;
        self.original = false;
        self.playing = true;
        self.section = 0;
        if self.prefs["selected"] != self.id {
            self.prefs["selected"] = json!(self.id);
            let _ = prefs(&self.prefs);
        }
    }
    fn refresh_items(&mut self) {
        self.library_modified = library_modified();
        self.items = list();
    }
    fn favorite(&self, id: &str) -> bool {
        self.prefs["favorites"]
            .as_array()
            .is_some_and(|favorites| favorites.iter().any(|item| item == id))
    }
    fn import(&mut self, path: &Path) {
        match library_import(path) {
            Ok(id) => {
                self.refresh_items();
                self.search.clear();
                self.favorite_only = false;
                self.select(&id);
                self.msg("Saved to your local library")
            }
            Err(e) => self.msg(format!("Import failed · {e:#}")),
        }
    }
    fn save(&mut self, copy: bool) -> Result<()> {
        let replace = (!copy && !self.id.is_empty() && START.get(&self.id).is_none())
            .then_some(self.id.as_str());
        self.id = save_live(&self.s, replace)?;
        self.initial = self.s.clone();
        self.refresh_items();
        self.prefs["selected"] = json!(self.id);
        prefs(&self.prefs)?;
        self.thumbs.remove(&self.id);
        self.msg("Saved to your library");
        Ok(())
    }
    fn monitor_label(&self) -> String {
        match self.monitor.as_deref() {
            None => "All monitors".into(),
            Some(PRIMARY) => "Primary monitor".into(),
            Some(key) => target_status(&self.status, Some(key))
                .map(|m| format!("Monitor {}", m["number"]))
                .unwrap_or_else(|| "Disconnected".into()),
        }
    }
    fn playback(&mut self, cmd: &str) {
        if cmd == "apply" && (self.s != self.initial || self.id.is_empty()) {
            if let Err(e) = self.save(false) {
                self.msg(format!("{e:#}"));
                return;
            }
        }
        match control_selected(cmd, &self.id, self.monitor.as_deref()) {
            Ok(s) => {
                self.status = s;
                self.msg(if cmd == "apply" {
                    "Wallpaper applied. Close Atmos to keep it running in the tray."
                } else {
                    "Playback updated"
                })
            }
            Err(e) => self.msg(format!("{e:#}")),
        }
    }
    fn restore(&mut self, redo: bool) {
        let (a, b) = if redo {
            (&mut self.redo, &mut self.undo)
        } else {
            (&mut self.undo, &mut self.redo)
        };
        if let Some(v) = a.pop() {
            b.push(std::mem::replace(&mut self.s, v));
            self.idx = self.idx.min(layers(&self.s).len());
            self.original = false;
            self.err.clear()
        }
    }
    fn header(&mut self, ui: &mut Ui) {
        ui.horizontal_centered(|ui| {
            ui.image((self.logo.id(), vec2(32., 32.)));
            ui.label(Text::new("Atmos").color(Color::WHITE).size(22.).strong());
            ui.add_space(22.);
            for (edit, name) in [(false, "Library"), (true, "Studio")] {
                let active = self.edit == edit;
                let text = Text::new(name)
                    .size(14.)
                    .color(if active { CYAN } else { MUTED });
                let tab = ui.add(e::Button::new(text).frame(false).min_size(vec2(76., 34.)));
                if active || tab.hovered() || tab.has_focus() {
                    ui.painter().hline(
                        tab.rect.x_range(),
                        ui.max_rect().bottom() + 8.,
                        (2., if active { CYAN } else { MUTED }),
                    );
                }
                if tab.clicked() {
                    self.edit = edit;
                }
            }
            ui.add_space(8.);
            if ui.button("Import").clicked() {
                if let Some(p) = choose() {
                    self.import(&p)
                }
            }
            if ui.button("Settings").clicked() {
                (self.startup, self.startup_error) = Startup::detect();
                self.dialog = true
            }
            ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                if primary(
                    ui,
                    if self.s == self.initial {
                        "Apply wallpaper"
                    } else {
                        "Save & apply"
                    },
                ) {
                    self.playback("apply")
                }
                let displays = self.status["monitors"].as_array().into_iter().flatten();
                e::ComboBox::from_id_salt("monitors")
                    .selected_text(self.monitor_label())
                    .show_ui(ui, |ui| {
                        ui.selectable_value(&mut self.monitor, Some(PRIMARY.into()), "Primary monitor")
                            .on_hover_text("Use the current Windows primary display. The wallpaper stays with that screen.");
                        ui.selectable_value(&mut self.monitor, None, "All monitors")
                            .on_hover_text("Apply to every monitor, including future connections. This replaces individual assignments.");
                        ui.separator();
                        for m in displays {
                            let n = &m["number"];
                            let Some(key) = m["display_key"].as_str() else {
                                ui.weak(format!("Monitor {n}    No unique ID"));
                                continue;
                            };
                            let primary = if m["primary"] == true { "   ·   Primary" } else { "" };
                            let scene = self.items.iter()
                                .find(|(id, _)| m["id"] == *id)
                                .and_then(|(_, s)| s["name"].as_str())
                                .unwrap_or("No wallpaper");
                            ui.selectable_value(
                                &mut self.monitor,
                                Some(key.to_owned()),
                                format!("Monitor {n}    {} × {}{primary}   ·   {scene}", m["width"], m["height"]),
                            );
                        }
                        if ui.button("Identify displays").clicked() {
                            identify()
                        }
                    });
                if self.edit && ui.button("Save").clicked() {
                    if let Err(e) = self.save(false) {
                        self.msg(format!("{e:#}"))
                    }
                }
            });
        });
    }
    fn browser(&mut self, ui: &mut Ui) {
        ui.horizontal(|ui| {
            ui.heading("Wallpapers");
            ui.label(
                Text::new(self.items.len().to_string())
                    .size(12.)
                    .color(MUTED),
            );
            ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                let only = self.favorite_only;
                ui.toggle_value(
                    &mut self.favorite_only,
                    Text::new("★").color(if only { SUN } else { MUTED }),
                )
                .on_hover_text("Show favorites only");
            });
        });
        ui.add_space(6.);
        ui.add(
            e::TextEdit::singleline(&mut self.search)
                .margin(e::Margin::symmetric(9, 8))
                .hint_text("Find a wallpaper")
                .desired_width(f32::INFINITY),
        );
        ui.add_space(6.);
        let mut selected = None;
        let query = self.search.to_lowercase();
        e::ScrollArea::vertical().show(ui, |ui| {
            let mut matches = 0;
            for custom in [true, false] {
                let mut first = true;
                for (id, s) in &self.items {
                    let name = s["name"].as_str().unwrap_or("Scene");
                    if START.get(id).is_some() == custom
                        || !query.is_empty() && !name.to_lowercase().contains(&query)
                        || self.favorite_only && !self.favorite(id)
                    {
                        continue;
                    }
                    if first {
                        caption(ui, if custom { "My scenes" } else { "Included" });
                        first = false
                    }
                    matches += 1;
                    let thumb_w = (ui.available_width() * 0.37).clamp(58., 94.);
                    let (rect, r) = ui.allocate_exact_size(
                        vec2(ui.available_width(), thumb_w * 9. / 16. + 16.),
                        e::Sense::click(),
                    );
                    if !ui.is_rect_visible(rect) {
                        continue;
                    }
                    let p = ui.painter().clone();
                    let active = self.id == *id;
                    if active || r.hovered() || r.has_focus() {
                        p.rect_filled(rect, 7, if active { SELECTED } else { EDGE });
                    }
                    if active {
                        p.vline(
                            rect.left() + 1.,
                            rect.top() + 8. ..=rect.bottom() - 8.,
                            (2., CYAN),
                        );
                    }
                    if r.has_focus() {
                        p.rect_stroke(rect, 6, (1., CYAN), e::StrokeKind::Inside);
                    }
                    let thumb = e::Rect::from_min_size(
                        rect.min + vec2(8., 8.),
                        vec2(thumb_w, thumb_w * 9. / 16.),
                    );
                    if self.focused && !self.thumbs.contains_key(id) {
                        let texture = if active {
                            None
                        } else if let Some(key) = s["background"]["image"].as_str() {
                            asset(key)
                                .ok()
                                .and_then(|p| bytes(&p).ok())
                                .and_then(|data| decode(&data).ok())
                                .map(|im| image::imageops::thumbnail(&im, 192, 108))
                        } else if world(s).is_none() {
                            Renderer::new(s, 176, 99)
                                .and_then(|mut r| r.frame(s, 1.5).map(|o| o.read()))
                                .ok()
                                .and_then(|b| image::RgbaImage::from_raw(176, 99, b))
                                .map(|v| image::imageops::thumbnail(&v, 192, 108))
                        } else {
                            None
                        };
                        unsafe { gl::BindFramebuffer(gl::FRAMEBUFFER, 0) }
                        if let Some(im) = texture {
                            self.thumbs.insert(
                                id.clone(),
                                ui.ctx().load_texture(
                                    id,
                                    e::ColorImage::from_rgba_unmultiplied([192, 108], &im),
                                    Default::default(),
                                ),
                            );
                        }
                    }
                    if let Some(tex) = self.thumbs.get(id) {
                        e::Image::new(tex).corner_radius(5).paint_at(ui, thumb)
                    } else {
                        let colors = &s["background"]["colors"];
                        let bg = colors[0]
                            .as_str()
                            .and_then(|k| Color::from_hex(k).ok())
                            .unwrap_or(Color::from_rgb(46, 65, 79));
                        p.rect_filled(thumb, 6, bg);
                        p.text(
                            thumb.center(),
                            e::Align2::CENTER_CENTER,
                            if world(s).is_some() { "3D" } else { "+" },
                            e::FontId::proportional(15.),
                            Color::WHITE,
                        );
                    }
                    p.with_clip_rect(rect).text(
                        rect.left_center() + vec2(thumb_w + 18., -9.),
                        e::Align2::LEFT_CENTER,
                        name,
                        e::FontId::proportional(14.),
                        if active { CYAN } else { Color::WHITE },
                    );
                    p.with_clip_rect(rect).text(
                        rect.left_center() + vec2(thumb_w + 18., 10.),
                        e::Align2::LEFT_CENTER,
                        if world(s).is_some() {
                            "3D environment"
                        } else if layers(s).iter().any(|l| l["type"] == "landscape") {
                            "Landscape"
                        } else if moving(s) {
                            "Animated"
                        } else if clock_visible(s) {
                            "Clock"
                        } else {
                            "Still"
                        },
                        e::FontId::proportional(11.),
                        MUTED,
                    );
                    if r.on_hover_text(name)
                        .on_hover_cursor(e::CursorIcon::PointingHand)
                        .clicked()
                    {
                        selected = Some(id.clone())
                    }
                }
            }
            if matches == 0 {
                ui.label(Text::new("No matching wallpapers").color(MUTED));
            }
        });
        if let Some(id) = selected {
            self.select(&id)
        }
    }
    fn stack(&mut self, ui: &mut Ui) {
        ui.horizontal(|ui| {
            ui.heading("Layers");
            ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                ui.menu_button("+ Add", |ui| {
                    for kind in [
                        "landscape",
                        "glow",
                        "ripples",
                        "beacon",
                        "aurora",
                        "meteors",
                        "rain",
                        "clouds",
                        "fireflies",
                        "snow",
                        "birds",
                        "petals",
                        "trees",
                        "stars",
                        "glints",
                        "hills",
                        "waves",
                        "orb",
                        "text",
                        "clock",
                        "tint",
                        "image",
                        "cutout",
                        "world",
                    ] {
                        if kind == "landscape" && layers(&self.s).iter().any(|l| l["type"] == kind)
                        {
                            continue;
                        }
                        if kind == "world" && world(&self.s).is_some() {
                            continue;
                        }
                        if ui.button(title(kind)).clicked() {
                            let mut new = json!({"type":kind});
                            if kind == "landscape" {
                                let bg = &self.s["background"];
                                new["image"] = if landscape_effects(bg).is_empty() {
                                    json!("beacon.jpg")
                                } else {
                                    bg["image"].clone()
                                };
                            }
                            if kind == "image" || kind == "world" {
                                let Some(p) = choose() else { return };
                                match import(&p) {
                                    Ok(s) if kind == "world" && world(&s).is_some() => {
                                        new = s["layers"][0].clone();
                                        if s["weather"].is_object() {
                                            self.s["weather"] = s["weather"].clone()
                                        }
                                        self.s["aspect"] = s["aspect"].clone()
                                    }
                                    Ok(s)
                                        if kind == "image"
                                            && s["background"]["image"].is_string() =>
                                    {
                                        new["image"] = s["background"]["image"].clone()
                                    }
                                    _ => {
                                        self.msg("Choose the matching image or GLB file");
                                        return;
                                    }
                                }
                            }
                            if kind == "cutout" {
                                new["points"] =
                                    json!([[0.2, 0.6], [0.8, 0.6], [0.8, 0.9], [0.2, 0.9]])
                            }
                            let a = self.s["layers"].as_array_mut().unwrap();
                            self.idx = if kind == "world" { 0 } else { a.len() };
                            a.insert(self.idx, new);
                            self.section = 0;
                            ui.close_menu();
                        }
                    }
                });
            });
        });
        ui.add_space(8.);
        let len = layers(&self.s).len();
        e::ScrollArea::vertical()
            .id_salt("stack")
            .max_height((ui.available_height() - 190.).max(130.))
            .show(ui, |ui| {
                for i in (0..len).rev() {
                    let l = &mut self.s["layers"][i];
                    let name = l["label"]
                        .as_str()
                        .filter(|x| !x.is_empty())
                        .map(str::to_owned)
                        .unwrap_or_else(|| title(l["type"].as_str().unwrap_or("")));
                    ui.push_id(i, |ui| {
                        ui.horizontal(|ui| {
                            let mut enabled = on(l, "visible");
                            if ui
                                .checkbox(&mut enabled, "")
                                .on_hover_text("Show this layer")
                                .changed()
                            {
                                l["visible"] = json!(enabled)
                            }
                            if ui
                                .add_sized(
                                    [ui.available_width(), 32.],
                                    e::Button::new(name).selected(self.idx == i).truncate(),
                                )
                                .clicked()
                            {
                                self.idx = i;
                                self.section = 0
                            }
                        });
                    });
                }
                if ui.selectable_label(self.idx == len, "Background").clicked() {
                    self.idx = len;
                    self.solo = false
                }
            });
        ui.separator();
        ui.horizontal(|ui| {
            if ui
                .add_enabled(self.idx + 1 < len, e::Button::new("↑"))
                .on_hover_text("Move forward")
                .clicked()
            {
                self.s["layers"]
                    .as_array_mut()
                    .unwrap()
                    .swap(self.idx, self.idx + 1);
                self.idx += 1
            }
            if ui
                .add_enabled(self.idx > 0 && self.idx < len, e::Button::new("↓"))
                .on_hover_text("Move backward")
                .clicked()
            {
                self.s["layers"]
                    .as_array_mut()
                    .unwrap()
                    .swap(self.idx, self.idx - 1);
                self.idx -= 1
            }
            if self.idx < len {
                ui.toggle_value(&mut self.solo, "Solo");
                if ui.button("Delete").clicked() {
                    self.s["layers"].as_array_mut().unwrap().remove(self.idx);
                    self.idx = self.idx.saturating_sub(1);
                    self.solo = false
                }
            }
        });
        if self.idx < len
            && !matches!(
                self.s["layers"][self.idx]["type"].as_str(),
                Some("world" | "program" | "landscape")
            )
            && ui.button("Duplicate layer").clicked()
        {
            let a = self.s["layers"].as_array_mut().unwrap();
            a.insert(self.idx + 1, a[self.idx].clone());
            self.idx += 1
        }
        ui.add_space(10.);
        caption(ui, "Scene");
        if ui.button("Edit scene JSON").clicked() {
            self.code = serde_json::to_string_pretty(&self.s).ok()
        }
        if ui.button("Save as a new copy").clicked() {
            if let Err(e) = self.save(true) {
                self.msg(format!("{e:#}"))
            }
        }
        if !self.id.is_empty() && self.s == self.initial && START.get(&self.id).is_none() {
            ui.menu_button("Remove from library", |ui| {
                ui.label("Remove this saved scene?");
                ui.label("The original file will be kept.");
                if ui.button("Remove scene").clicked() {
                    let active = self.status["monitors"]
                        .as_array()
                        .is_some_and(|a| a.iter().any(|x| x["id"] == self.id));
                    if active {
                        self.msg("Stop this wallpaper first")
                    } else if let Err(e) =
                        scene_path(&self.id).and_then(|p| Ok(std::fs::remove_file(p)?))
                    {
                        self.msg(e.to_string())
                    } else {
                        self.refresh_items();
                        self.select(DEFAULT_SCENE);
                    }
                    ui.close_menu();
                }
            });
        }
        if ui.button("New scene").clicked() {
            if self.s != self.initial {
                self.msg("Save or reset your edits first")
            } else {
                self.id.clear();
                self.s = json!({"name":"Untitled","aspect":16./9.,"background":{"colors":["#112338","#54798a"]},"layers":[]});
                self.idx = 0;
                self.initial = V::Null;
                self.undo.clear();
                self.redo.clear();
                self.renderer = None;
                self.solo = false
            }
        }
    }
    fn inspect(&mut self, ui: &mut Ui) {
        let idx = if self.edit {
            self.idx
        } else {
            layers(&self.s)
                .iter()
                .position(|l| l["type"] == "world")
                .unwrap_or(self.idx)
        };
        let count = layers(&self.s).len();
        let model = self.renderer.as_ref().and_then(|r| r.model.as_ref());
        let rig = model.is_some_and(|m| m.rig.is_some());
        let is_world = idx < count && self.s["layers"][idx]["type"] == "world";
        ui.heading(if !self.edit {
            "Quick controls"
        } else {
            "Inspector"
        });
        ui.add_space(8.);
        if !self.edit && !is_world {
            caption(ui, "Visibility");
            for l in self.s["layers"].as_array_mut().unwrap().iter_mut().rev() {
                let name = l["label"]
                    .as_str()
                    .map(str::to_string)
                    .unwrap_or_else(|| title(l["type"].as_str().unwrap()));
                toggle(ui, l, "visible", &name);
                if l["type"] == "landscape" && on(l, "visible") {
                    for &field in landscape_effects(l) {
                        toggle(ui, l, field, &landscape_title(field));
                    }
                }
            }
            if count == 0 {
                ui.label("Open Studio to add layers.");
            }
        } else if idx >= count {
            let bg = &mut self.s["background"];
            caption(ui, "Background");
            if let Some(c) = bg.get_mut("colors").and_then(V::as_array_mut) {
                ui.horizontal(|ui| {
                    for color in c.iter_mut() {
                        tint(ui, color)
                    }
                    if c.len() == 2 {
                        if ui.button("+ Stop").clicked() {
                            c.insert(1, json!("#6787a4"))
                        }
                    } else if ui.button("− Stop").clicked() {
                        c.remove(1);
                    }
                });
                parameter(
                    ui,
                    bg,
                    "angle",
                    &json!({"minimum":0,"maximum":360,"default":90}),
                );
            } else if ui.button("Use a gradient").clicked() {
                *bg = json!({"colors":["#253351","#0a1726"]})
            }
            if ui.button("Choose background photo").clicked() {
                if let Some(p) = choose() {
                    match import(&p) {
                        Ok(v) if v["background"]["image"].is_string() => {
                            *bg = v["background"].clone();
                            if count == 0 {
                                self.s["aspect"] = v["aspect"].clone();
                            }
                        }
                        _ => {
                            self.msg("Choose a photo");
                            return;
                        }
                    }
                }
            }
        } else {
            let l = &mut self.s["layers"][idx];
            let kind = l["type"].as_str().unwrap_or("").to_string();
            if let Some(spec) = fields(&kind) {
                if is_world {
                    if self.edit {
                        ui.horizontal_wrapped(|ui| {
                            ui.selectable_value(&mut self.section, 0, "Effects");
                            ui.selectable_value(&mut self.section, 1, "Tuning");
                            if !rig {
                                ui.selectable_value(&mut self.section, 2, "Objects");
                            } else {
                                ui.selectable_value(&mut self.section, 3, "Looks");
                            }
                        });
                    }
                    if self.section == 0 || !self.edit {
                        caption(ui, if rig { "Simulation" } else { "3D environment" });
                        for &k in if rig { &EFFECTS[..] } else { &WORLD[..] } {
                            let name = if rig {
                                title(k)
                            } else {
                                match k {
                                    "lights" => "Scene lights".into(),
                                    "fireflies" => "Fireflies".into(),
                                    "water" => "Water ripples".into(),
                                    _ => title(k),
                                }
                            };
                            toggle(ui, l, k, &name)
                        }
                    } else if self.section == 3 && rig {
                        caption(ui, "Weather presets");
                        ui.label(Text::new("Try a starting point, then fine-tune it. Undo restores the previous settings.").size(12.).color(MUTED));
                        for (name, rain, humidity, wind, gust, lights, mist) in [
                            ("Clear after rain", 0., 0.30, 0.07, 0.25, 0.82, false),
                            ("Light drizzle", 0.43, 0.63, 0.12, 0.42, 0.93, true),
                            ("Passing storm", 1.65, 0.89, -0.48, 0.96, 1.15, true),
                            ("Parked at night", 0., 0.78, 0.16, 0.53, 0., true),
                        ] {
                            if ui
                                .add_sized([ui.available_width(), 32.], e::Button::new(name))
                                .clicked()
                            {
                                l["rain"] = json!(rain > 0.);
                                l["density"] = json!(if rain > 0. { rain } else { 1. });
                                l["clouds"] = json!(humidity > 0.4);
                                l["humidity"] = json!(humidity);
                                l["lights"] = json!(lights > 0.);
                                l["headlight_power"] = json!(if lights > 0. { lights } else { 1. });
                                l["fog"] = json!(mist);
                                l["exhaust"] = json!(lights > 0.);
                                self.s["weather"]["wind"] = json!(wind);
                                self.s["weather"]["gusts"] = json!(gust);
                                return;
                            }
                        }
                    } else if self.section == 1 || rig {
                        for (name, keys) in if rig {
                            [
                                ("Atmosphere", &["density", "humidity", "idle"][..]),
                                ("Lighting", &["headlight_power", "streetlight_power"][..]),
                            ]
                        } else {
                            [
                                ("Perspective", &["camera", "yaw", "pitch", "zoom"][..]),
                                ("Sun and weather", &["sun", "elevation", "density"][..]),
                            ]
                        } {
                            caption(ui, name);
                            for &k in keys {
                                parameter(ui, l, k, &spec[k]);
                            }
                        }
                        caption(ui, "Layer");
                        for k in ["opacity", "speed", "label"] {
                            parameter(ui, l, k, &spec[k])
                        }
                    } else if let Some(m) = model {
                        caption(ui, "Object motion");
                        for (i, node) in &m.nodes {
                            ui.push_id(i, |ui| {
                                ui.label(Text::new(format!("{i}   {}", node.name)).size(13.));
                                let key = i.to_string();
                                let current =
                                    l["objects"][&key].as_str().unwrap_or(&node.mode).to_owned();
                                e::ComboBox::from_id_salt("behavior")
                                    .selected_text(title(&current))
                                    .show_ui(ui, |ui| {
                                        for mode in MODES {
                                            if ui
                                                .selectable_label(mode == current, title(mode))
                                                .clicked()
                                            {
                                                l["objects"][&key] = json!(mode)
                                            }
                                        }
                                    });
                            });
                        }
                    }
                } else {
                    caption(ui, &title(&kind));
                    if kind == "landscape" {
                        parameter(ui, l, "image", &spec["image"]);
                        for &field in landscape_effects(l) {
                            toggle(ui, l, field, &landscape_title(field));
                        }
                    }
                    for k in [
                        "label", "text", "format", "color", "shadow", "opacity", "size", "x", "y",
                        "width", "height", "speed", "count", "coverage", "flex", "ground",
                        "splashes",
                    ] {
                        if !spec[k].is_null() {
                            parameter(ui, l, k, &spec[k])
                        }
                    }
                    if kind == "cutout" {
                        ui.label("Drag the handles in the preview to trace your mask.");
                        if let Some(v) = l.get_mut("points").and_then(V::as_array_mut) {
                            ui.horizontal(|ui| {
                                if v.len() < 256 && ui.button("+ Point").clicked() {
                                    v.push(json!([0.5, 0.5]))
                                }
                                if v.len() > 3 && ui.button("− Point").clicked() {
                                    v.pop();
                                }
                            });
                        }
                    }
                }
            }
        }
        ui.add_space(12.);
        ui.separator();
        caption(ui, "Weather");
        let mut weather = self.s.get("weather").cloned().unwrap_or(json!({}));
        let prior = weather.clone();
        for k in ["wind", "gusts", "seed"] {
            parameter(
                ui,
                &mut weather,
                k,
                &SCHEMA["properties"]["weather"]["properties"][k],
            );
        }
        if weather != prior {
            self.s["weather"] = weather;
        }
        if self.edit {
            ui.separator();
            caption(ui, "Canvas");
            ui.horizontal_wrapped(|ui| {
                for (a, b) in [(16, 9), (21, 9), (16, 10), (9, 16)] {
                    if ui.button(format!("{a}∶{b}")).clicked() {
                        self.s["aspect"] = json!(a as f64 / b as f64)
                    }
                }
            });
            if rig {
                ui.label(
                    Text::new("Fixed Blender camera. Changing the canvas can crop the image.")
                        .size(12.)
                        .color(MUTED),
                );
            }
        }
    }
    // Retain the rendered scene across animation frames. Only Solo needs a
    // private copy to change layer visibility without touching the draft.
    fn prepare_preview(&mut self) -> bool {
        let mut view = Cow::Borrowed(if self.original && !self.initial.is_null() {
            &self.initial
        } else {
            &self.s
        });
        if self.solo && self.edit && !self.original {
            for (i, layer) in view.to_mut()["layers"]
                .as_array_mut()
                .unwrap()
                .iter_mut()
                .enumerate()
            {
                layer["visible"] = json!(i == self.idx);
            }
        }
        if self.last == *view {
            return false;
        }
        if self.last["aspect"] != view["aspect"]
            || world(&self.last).map(|l| &l["model"]) != world(&view).map(|l| &l["model"])
        {
            self.renderer = None;
        }
        // Keep the animation clock running while dragging a tuning control.
        if !self
            .schedule
            .as_ref()
            .is_some_and(|s| s.moving && moving(&view))
        {
            self.schedule = None;
        }
        self.last = view.into_owned();
        self.err.clear();
        true
    }
    fn draw_preview(
        &mut self,
        frame: &mut eframe::Frame,
        ctx: &e::Context,
        changed: bool,
    ) -> Result<e::TextureId> {
        if !self.focused && !changed {
            if let (Some(schedule), Some((id, _))) = (&mut self.schedule, self.texture) {
                schedule.update(Instant::now(), 0);
                return Ok(id);
            }
        }
        let to_show = &self.last;
        let aspect = n(to_show, "aspect", 16. / 9.);
        let w = (1152f32.min(800. * aspect)).round() as i32;
        let h = (w as f32 / aspect).round() as i32;
        let rebuild = self.renderer.is_none();
        if rebuild {
            self.renderer = Some(Renderer::new(to_show, w, h)?);
        }
        let r = self.renderer.as_mut().unwrap();
        let now = Instant::now();
        let fps = frame_limit(&self.prefs, self.status["on_battery"] == true);
        let reset = rebuild || self.schedule.is_none();
        if reset {
            self.schedule = Some(pacing::Schedule::new(to_show, now, self.t, fps));
        }
        let schedule = self.schedule.as_mut().unwrap();
        let active = self.focused && self.playing;
        let previous = schedule.time;
        let tick = schedule.update(now, if active { fps } else { 0 });
        if active {
            if let Some(deadline) = schedule.due {
                repaint_at(ctx, deadline);
            }
        }
        if changed || tick || reset || self.texture.is_none() {
            // The scheduler measures active wall time. Preview speed and
            // scrubbing only affect the simulation clock.
            self.t += (schedule.time - previous).min(0.2) * self.rate;
            let output = r.frame(to_show, self.t)?;
            if self.texture.is_none() {
                unsafe {
                    let mut tex = 0;
                    gl::GenTextures(1, &mut tex);
                    crate::gpu::bind(0, tex);
                    crate::gpu::filter(gl::TEXTURE_2D, gl::TEXTURE_MIN_FILTER, gl::LINEAR);
                    crate::gpu::filter(gl::TEXTURE_2D, gl::TEXTURE_MAG_FILTER, gl::LINEAR);
                    crate::gpu::clamp();
                    let id = frame.register_native_glow_texture(glow::NativeTexture(
                        std::num::NonZeroU32::new(tex).context("Preview texture")?,
                    ));
                    self.texture = Some((id, tex));
                }
            }
            unsafe {
                crate::gpu::bind(0, self.texture.unwrap().1);
                gl::BindFramebuffer(gl::READ_FRAMEBUFFER, output.fbo);
                if rebuild {
                    gl::TexImage2D(
                        gl::TEXTURE_2D,
                        0,
                        gl::SRGB8_ALPHA8 as _,
                        w,
                        h,
                        0,
                        gl::RGBA,
                        gl::UNSIGNED_BYTE,
                        std::ptr::null(),
                    );
                }
                gl::CopyTexSubImage2D(gl::TEXTURE_2D, 0, 0, 0, 0, 0, w, h);
                gl::BindFramebuffer(gl::FRAMEBUFFER, 0);
            }
            if !self.thumbs.contains_key(&self.id) && !self.id.is_empty() {
                let im = image::RgbaImage::from_raw(w as _, h as _, output.read()).unwrap();
                let small = image::imageops::thumbnail(&im, 192, 108);
                self.thumbs.insert(
                    self.id.clone(),
                    ctx.load_texture(
                        &self.id,
                        e::ColorImage::from_rgba_unmultiplied([192, 108], &small),
                        Default::default(),
                    ),
                );
                unsafe { gl::BindFramebuffer(gl::FRAMEBUFFER, 0) }
            }
        }
        Ok(self.texture.unwrap().0)
    }
    fn canvas(&mut self, ui: &mut Ui, frame: &mut eframe::Frame) {
        if !self.full {
            ui.horizontal(|ui| {
                let name = self.s["name"].as_str().unwrap_or_default();
                if self.edit {
                    let mut value = name.to_owned();
                    if ui
                        .add(
                            e::TextEdit::singleline(&mut value)
                                .font(e::TextStyle::Heading)
                                .desired_width((ui.available_width() - 225.).max(120.))
                                .char_limit(72),
                        )
                        .changed()
                    {
                        self.s["name"] = json!(value)
                    }
                } else {
                    ui.allocate_ui_with_layout(
                        vec2((ui.available_width() - 122.).max(48.), 36.),
                        e::Layout::left_to_right(e::Align::Center),
                        |ui| {
                            ui.add(
                                e::Label::new(
                                    Text::new(name).size(28.).strong().color(Color::WHITE),
                                )
                                .truncate(),
                            )
                            .on_hover_text(name);
                        },
                    );
                }
                ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                    if self.edit {
                        if ui
                            .add_enabled(!self.redo.is_empty(), e::Button::new("Redo"))
                            .clicked()
                        {
                            self.restore(true)
                        }
                        if ui
                            .add_enabled(!self.undo.is_empty(), e::Button::new("Undo"))
                            .clicked()
                        {
                            self.restore(false)
                        }
                    } else {
                        let favorite = self.favorite(&self.id);
                        if ui
                            .button(if favorite {
                                Text::new("★ Favorite").color(SUN)
                            } else {
                                Text::new("☆ Favorite")
                            })
                            .clicked()
                        {
                            let mut likes = self.prefs["favorites"]
                                .as_array()
                                .cloned()
                                .unwrap_or_default();
                            if favorite {
                                likes.retain(|v| *v != self.id)
                            } else {
                                likes.push(json!(self.id))
                            }
                            self.prefs["favorites"] = V::Array(likes);
                            let _ = prefs(&self.prefs);
                        }
                    }
                });
            });
            ui.add_space(9.);
        }
        let changed = self.prepare_preview();
        let ar = n(&self.last, "aspect", 16. / 9.);
        let reserve = if self.full { 48. } else { 128. };
        let width = ui
            .available_width()
            .min((ui.available_height() - reserve).max(120.) * ar);
        let (rect, resp) = ui.allocate_exact_size(
            vec2(ui.available_width(), width / ar),
            e::Sense::click_and_drag(),
        );
        let rect = e::Rect::from_center_size(rect.center(), vec2(width, width / ar));
        let p = ui.painter().clone();
        if self.err.is_empty() {
            match self.draw_preview(frame, ui.ctx(), changed) {
                Ok(id) => {
                    p.image(
                        id,
                        rect,
                        e::Rect::from_min_max(e::Pos2::ZERO, e::pos2(1., 1.)),
                        Color::WHITE,
                    );
                }
                Err(e) => {
                    self.err = format!("{e:#}");
                    unsafe { gl::BindFramebuffer(gl::FRAMEBUFFER, 0) }
                }
            }
        }
        if !self.err.is_empty() {
            ui.colored_label(Color::LIGHT_RED, &self.err);
        }
        if self.grid {
            for i in 1..10 {
                let f = i as f32 / 10.;
                for (a, b) in [(vec2(f, 0.), vec2(f, 1.)), (vec2(0., f), vec2(1., f))] {
                    p.line_segment(
                        [rect.min + a * rect.size(), rect.min + b * rect.size()],
                        (1., CYAN.gamma_multiply(0.45)),
                    );
                }
            }
        }
        if self.edit && !self.original && self.idx < layers(&self.s).len() {
            let l = &mut self.s["layers"][self.idx];
            if let Some(spec) = fields(l["type"].as_str().unwrap_or("")) {
                if let Some(points) = l.get_mut("points").and_then(V::as_array_mut) {
                    for (i, pt) in points.iter_mut().enumerate() {
                        let pos = rect.min
                            + rect.size()
                                * vec2(
                                    pt[0].as_f64().unwrap_or(0.) as _,
                                    pt[1].as_f64().unwrap_or(0.) as _,
                                );
                        p.circle_filled(pos, 5., CYAN);
                        let r = ui.interact(
                            e::Rect::from_center_size(pos, vec2(20., 20.)),
                            ui.id().with(i),
                            e::Sense::drag(),
                        );
                        if r.dragged() {
                            if let Some(px) = r.interact_pointer_pos() {
                                let v = (px - rect.min) / rect.size();
                                *pt = json!([v.x.clamp(0., 1.), v.y.clamp(0., 1.)]);
                            }
                        }
                    }
                } else if spec.get("x").is_some() && spec.get("y").is_some() {
                    let pos = rect.min + rect.size() * vec2(n(l, "x", 0.5), n(l, "y", 0.5));
                    p.circle_stroke(pos, 6., (1.5, CYAN));
                    if let Some(px) = resp.interact_pointer_pos().filter(|p| rect.contains(*p)) {
                        let v = (px - rect.min) / rect.size();
                        l["x"] = json!(v.x);
                        l["y"] = json!(v.y);
                    }
                }
            }
        }
        ui.add_space(7.);
        let inline_customize = !self.full && !self.edit && ui.available_width() > 494.;
        ui.horizontal_wrapped(|ui| {
            if ui.available_width() < 470. {
                ui.spacing_mut().item_spacing.x = 5.;
                ui.spacing_mut().button_padding.x = 6.;
            }
            if ui
                .button(if self.playing { "Pause" } else { "Play" })
                .clicked()
            {
                self.playing = !self.playing;
                ui.ctx().request_repaint();
            }
            if ui.button("↺").on_hover_text("Restart simulation").clicked() {
                self.t = 0.;
                self.schedule = None;
                self.err.clear();
                ui.ctx().request_repaint();
            }
            ui.label(
                Text::new(format!("{:02}:{:04.1}", self.t as u64 / 60, self.t % 60.))
                    .monospace()
                    .color(CYAN),
            );
            e::ComboBox::from_id_salt("speed")
                .width(65.)
                .selected_text(format!("{}×", self.rate))
                .show_ui(ui, |ui| {
                    for v in [0.25, 0.5, 1., 2.] {
                        ui.selectable_value(&mut self.rate, v, format!("{v}×"));
                    }
                });
            if self.edit {
                ui.toggle_value(&mut self.grid, "Grid");
                ui.add_enabled_ui(!self.initial.is_null(), |ui| {
                    ui.toggle_value(&mut self.original, "Original");
                });
            }
            if ui
                .button(if self.full { "Exit preview" } else { "Expand" })
                .clicked()
            {
                self.full = !self.full
            }
            if inline_customize {
                ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                    if ui.button("Customize in Studio").clicked() {
                        self.edit = true
                    }
                });
            }
        });
        if !self.full {
            if self.edit {
                let mut time = self.t.min(30.);
                ui.spacing_mut().slider_width = ui.available_width();
                if ui
                    .add(e::Slider::new(&mut time, 0.0..=30.0).show_value(false))
                    .on_hover_text("Scrub the first 30 seconds. Playback continues indefinitely.")
                    .changed()
                {
                    self.playing = false;
                    self.t = time;
                    self.schedule = None;
                    self.err.clear();
                    ui.ctx().request_repaint();
                }
            } else {
                ui.add_space(12.);
            }
            ui.horizontal_wrapped(|ui| {
                if self.s != self.initial {
                    if !self.edit && ui.button("Save changes").clicked() {
                        if let Err(e) = self.save(false) {
                            self.msg(format!("{e:#}"))
                        }
                    }
                    if ui.button("Reset edits").clicked() {
                        if self.initial.is_null() {
                            self.s = V::Null;
                            self.select(DEFAULT_SCENE)
                        } else {
                            self.s = self.initial.clone();
                            self.idx = 0;
                            self.solo = false
                        }
                    }
                }
                if self.edit && ui.button("Export PNG").clicked() {
                    if let Some(path) = rfd::FileDialog::new()
                        .set_file_name("Atmos.png")
                        .save_file()
                    {
                        match crate::commands::render(
                            &self.last,
                            (2560. * ar).min(2560.).round() as _,
                            (2560. / ar).min(2560.).round() as _,
                            self.t,
                            false,
                        )
                        .and_then(|png| Ok(std::fs::write(path, png)?))
                        {
                            Ok(()) => self.msg("Exported PNG"),
                            Err(e) => self.msg(format!("{e:#}")),
                        }
                    }
                }
                if !inline_customize && !self.edit && ui.button("Customize in Studio").clicked() {
                    self.edit = true
                }
            });
            if ui.available_height() >= 78.
                && self.schedule.as_ref().is_some_and(|s| s.moving)
                && (self.last["weather"].is_object()
                    || world(&self.last).is_some()
                    || layers(&self.last).iter().any(|l| l["type"] == "landscape"))
            {
                ui.add_space((ui.available_height() - 84.).max(0.));
                ui.separator();
                wind_trace(ui, &self.last, self.t);
            }
        }
    }
    fn display_settings(&mut self, ui: &mut Ui) {
        caption(ui, "Wallpaper framing");
        ui.label(
            Text::new("Fit shows the whole scene. Fill crops the edges to cover the screen.")
                .color(MUTED)
                .size(12.),
        );
        e::ScrollArea::vertical()
            .id_salt("display-settings")
            .max_height(218.)
            .show(ui, |ui| {
                for d in self.status["monitors"].as_array().into_iter().flatten() {
                    let Some(key) = d["display_key"].as_str() else {
                        continue;
                    };
                    ui.push_id(key, |ui| {
                        ui.label(format!(
                            "Monitor {}   ·   {} × {}   ·   {}",
                            d["number"],
                            d["width"],
                            d["height"],
                            d["state"].as_str().unwrap_or("idle")
                        ));
                        let mut framing =
                            crate::framing::Framing::from_settings(&self.prefs["framing"][key]);
                        let before = framing;
                        ui.horizontal(|ui| {
                            if ui.selectable_label(!framing.fill, "Fit").clicked() {
                                framing.fill = false;
                                framing.zoom = 100;
                            }
                            if ui.selectable_label(framing.fill, "Fill").clicked() {
                                framing.fill = true;
                                framing.zoom = 100;
                            }
                            ui.label("Zoom");
                            ui.add(e::Slider::new(&mut framing.zoom, 50..=150).suffix("%"));
                            if ui.button("Reset").clicked() {
                                framing = Default::default();
                            }
                        });
                        if framing != before {
                            if !self.prefs["framing"].is_object() {
                                self.prefs["framing"] = json!({});
                            }
                            self.prefs["framing"][key] =
                                json!({"fill":framing.fill,"zoom":framing.zoom});
                        }
                    });
                }
            });
    }
    fn settings_panel(&mut self, ui: &mut Ui) {
        ui.set_width(385.);
        let old = self.prefs.clone();
        caption(
            ui,
            concat!("Updates   ·   Atmos ", env!("CARGO_PKG_VERSION")),
        );
        toggle(ui, &mut self.prefs, "auto_updates", "Check GitHub daily");
        ui.horizontal(|ui| {
            if ui
                .add_enabled(!self.updates.busy(), e::Button::new("Check for updates"))
                .clicked()
            {
                self.updates.start(false);
                ui.ctx().request_repaint();
            }
            ui.hyperlink_to("Release notes", RELEASES);
        });
        if let Some(version) = &self.updates.available {
            ui.label(
                Text::new(format!("Atmos {version} is available"))
                    .color(SUN)
                    .strong(),
            );
            let clean = self.s == self.initial && self.code.is_none();
            ui.label(Text::new(if clean {
                "Atmos will close for installation and reopen automatically after a successful update."
            } else {
                "Save your changes before updating."
            }).size(12.).color(MUTED));
            if ui
                .add_enabled(
                    clean && !self.updates.busy(),
                    e::Button::new("Download and install"),
                )
                .clicked()
            {
                self.updates.start(true);
                ui.ctx().request_repaint();
            }
        }
        if !self.updates.message.is_empty() {
            ui.label(Text::new(&self.updates.message).color(MUTED).size(13.));
        }
        caption(ui, "Startup");
        let mut target = self.startup;
        if switch_clicked(ui, "Start Atmos with Windows", self.startup != Startup::Off) {
            target = if self.startup == Startup::Off {
                Startup::Normal
            } else {
                Startup::Off
            };
        }
        if self.startup != Startup::Off {
            ui.horizontal(|ui| {
                ui.selectable_value(&mut target, Startup::Normal, "Normal");
                ui.selectable_value(&mut target, Startup::Fast, "Fast");
            });
            let description = if self.startup == Startup::Fast {
                "Task Scheduler starts Atmos at sign-in, including on battery. Atmos waits for the desktop."
            } else {
                "Windows launches Atmos from the Startup folder. Choose Fast to use Task Scheduler at sign-in."
            };
            ui.label(Text::new(description).size(12.).color(MUTED));
        }
        if target != self.startup {
            match self.startup.switch(target) {
                Ok(()) => {
                    self.startup = target;
                    self.startup_error = None;
                }
                Err(err) => {
                    self.startup = Startup::detect().0;
                    self.startup_error = Some(format!("{err:#}"));
                }
            }
        }
        if let Some(error) = &self.startup_error {
            ui.label(
                Text::new(error)
                    .size(12.)
                    .color(Color::from_rgb(255, 178, 129)),
            );
        }
        if self.startup != Startup::Off {
            toggle(
                ui,
                &mut self.prefs,
                "start_in_tray",
                "Start in the system tray",
            );
            ui.label(Text::new("Restores each monitor’s last wallpaper at sign-in. With no wallpaper assigned, the library opens.").size(12.).color(MUTED));
        }
        caption(ui, "Playback");
        toggle(ui, &mut self.prefs, "low_impact", "Low impact");
        if on(&self.prefs, "low_impact") {
            ui.label(
                Text::new("Up to 15 FPS, or 10 on battery. Animated wallpapers use up to 1080p.")
                    .color(MUTED)
                    .size(12.),
            );
        }
        ui.horizontal(|ui| {
            ui.label("Frame limit");
            for fps in [10, 15, 24, 30, 45, 60] {
                if fps > 15 && on(&self.prefs, "low_impact") {
                    continue;
                }
                if ui
                    .selectable_label(frame_limit(&self.prefs, false) == fps, format!("{fps}"))
                    .clicked()
                {
                    self.prefs["fps"] = json!(fps)
                }
            }
        });
        toggle(
            ui,
            &mut self.prefs,
            "auto_pause",
            "Save power behind other apps",
        );
        if on(&self.prefs, "auto_pause") {
            ui.label(Text::new("Partly covered wallpapers run at up to 10 FPS. Fully covered wallpapers pause.").size(12.).color(MUTED));
        }
        ui.label(
            Text::new("Studio previews pause when you switch apps.")
                .size(12.)
                .color(MUTED),
        );
        self.display_settings(ui);
        if self.prefs != old {
            match prefs(&self.prefs).and_then(|_| control("configure", "", None)) {
                Ok(status) => self.status = status,
                Err(err) => self.msg(format!("Settings · {err:#}")),
            }
        }
        caption(ui, "Desktop");
        if self.status["all_monitors"] == true {
            ui.label(
                Text::new("All monitors is on. New screens get a wallpaper automatically.")
                    .color(MUTED)
                    .size(12.),
            );
            if ui
                .button("Use saved monitors only")
                .on_hover_text(
                    "Keep saved and currently identified screens. Leave new screens alone.",
                )
                .clicked()
            {
                match control("limit_to_saved", "", None) {
                    Ok(status) => self.status = status,
                    Err(e) => self.msg(format!("{e:#}")),
                }
            }
        }
        ui.horizontal(|ui| {
            ui.label(self.monitor_label());
            for cmd in ["pause", "resume", "stop"] {
                if ui.button(title(cmd)).clicked() {
                    self.playback(cmd)
                }
            }
        });
        if ui.button("Create or refresh desktop shortcut").clicked() {
            match create_shortcut() {
                Ok(()) => self.msg("Desktop shortcut ready"),
                Err(e) => self.msg(e.to_string()),
            }
        }
        caption(ui, "Agent tools");
        if ui.button("Copy MCP configuration").clicked() {
            if let Ok(path) = std::env::current_exe() {
                ui.ctx().copy_text(json!({"mcpServers":{"atmos":{"command":path.with_file_name("atmos-cli.exe"),"args":["mcp"]}}}).to_string());
                self.msg("Copied MCP configuration")
            }
        }
    }
    fn dialogs(&mut self, ctx: &e::Context) {
        let mut dialog = self.dialog;
        if dialog {
            e::Window::new("Atmos settings")
                .open(&mut dialog)
                .resizable(false)
                .collapsible(false)
                .vscroll(true)
                .default_height(720.)
                .max_height((ctx.screen_rect().height() - 85.).max(280.))
                .show(ctx, |ui| {
                    self.settings_panel(ui);
                });
            self.dialog = dialog;
        }
        let mut close = false;
        if let Some(code) = &mut self.code {
            let mut error = None;
            e::Window::new("Scene JSON")
                .default_width(580.)
                .show(ctx, |ui| {
                    e::ScrollArea::vertical().max_height(420.).show(ui, |ui| {
                        ui.add(
                            e::TextEdit::multiline(code)
                                .code_editor()
                                .desired_width(f32::INFINITY),
                        );
                    });
                    ui.horizontal(|ui| {
                        if ui.button("Cancel").clicked() {
                            close = true
                        }
                        if primary(ui, "Update preview") {
                            match serde_json::from_str::<V>(code)
                                .map_err(anyhow::Error::from)
                                .and_then(|s| {
                                    validate(&s)?;
                                    Ok(s)
                                }) {
                                Ok(v) => {
                                    self.s = v;
                                    self.idx = 0;
                                    close = true
                                }
                                Err(e) => error = Some(format!("{e:#}")),
                            }
                        }
                    });
                });
            if let Some(e) = error {
                self.msg(e)
            }
        }
        if close {
            self.code = None
        }
        if self.pending.is_some() || self.closing {
            e::Window::new("Unsaved changes")
                .collapsible(false)
                .resizable(false)
                .anchor(e::Align2::CENTER_CENTER, vec2(0., 0.))
                .show(ctx, |ui| {
                    ui.label("Save your edits before leaving this wallpaper?");
                    ui.horizontal(|ui| {
                        if ui.button("Cancel").clicked() {
                            self.pending = None;
                            self.closing = false;
                        }
                        let discard = ui.button("Discard").clicked();
                        let save = primary(ui, "Save");
                        if save || discard {
                            if save {
                                if let Err(e) = self.save(false) {
                                    self.msg(e.to_string());
                                    return;
                                }
                            }
                            if self.closing {
                                self.allow_close = true;
                                ctx.send_viewport_cmd(e::ViewportCommand::Close)
                            } else if let Some(id) = self.pending.take() {
                                self.s = self.initial.clone();
                                self.select(&id)
                            }
                        }
                    });
                });
        }
    }
}
impl eframe::App for Studio {
    fn update(&mut self, ctx: &e::Context, frame: &mut eframe::Frame) {
        if ctx.input(|i| i.viewport().close_requested())
            && !self.allow_close
            && self.s != self.initial
        {
            ctx.send_viewport_cmd(e::ViewportCommand::CancelClose);
            self.closing = true
        }
        let (focused, minimized) = ctx.input(|i| (i.focused, i.viewport().minimized == Some(true)));
        let active = focused && !minimized;
        let activated = !self.focused && active;
        let first_frame = ctx.cumulative_pass_nr() == 0;
        if first_frame || activated {
            // The tray and installer must also find a window opened in the background.
            unsafe { mark_editor() };
        }
        if first_frame || active != self.focused {
            self.focused = active;
            unsafe { editor_idle((!active) as _) };
        }
        let refresh = active && (activated || self.next_status <= Instant::now());
        if (refresh || self.updates.busy())
            && self.updates.poll(
                &mut self.prefs,
                self.s == self.initial && self.code.is_none() && !self.closing,
            )
        {
            self.allow_close = true;
            ctx.send_viewport_cmd(e::ViewportCommand::Close);
            return;
        }
        // Keep an update already in progress responsive even when minimized.
        if self.updates.busy() {
            ctx.request_repaint_after(Duration::from_millis(500));
        }
        if minimized {
            self.renderer = None;
            return;
        }
        if refresh {
            self.next_status = Instant::now() + Duration::from_secs(3);
            let returning = activated && !self.status.is_null();
            if let Ok(v) = control("status", "", None) {
                self.status = v
            }
            if self.s == self.initial {
                // Atmos saves via atomic replacement. A directory timestamp
                // avoids re-reading every scene (and legacy GLB) each poll.
                // Refresh on focus too, to include external in-place edits.
                let modified = library_modified();
                if returning || modified != self.library_modified {
                    self.library_modified = modified;
                    self.items = list();
                    if !self
                        .items
                        .iter()
                        .any(|(id, s)| *id == self.id && *s == self.s)
                    {
                        let id = self.id.clone();
                        self.select(&id);
                    }
                }
            }
        }
        if let Some(path) = ctx.input(|i| i.raw.dropped_files.first().and_then(|f| f.path.clone()))
        {
            self.import(&path)
        }
        if ctx.input(|i| i.key_pressed(e::Key::F11)) {
            self.full = !self.full
        }
        if ctx.input(|i| i.key_pressed(e::Key::Escape)) {
            self.full = false;
            self.dialog = false
        }
        if ctx.input(|i| i.modifiers.command && i.key_pressed(e::Key::S)) && self.code.is_none() {
            if let Err(e) = self.save(false) {
                self.msg(format!("{e:#}"))
            }
        }
        // Browsing a saved wallpaper needs no per-frame undo copies. Its
        // existing baseline is the undo entry if the first edit occurs.
        let draft = (self.s != self.initial).then(|| (self.s.clone(), self.initial.clone()));
        let old_id = self.id.clone();
        let undo_len = self.undo.len();
        let redo_len = self.redo.len();
        if !self.full {
            let shell = e::Frame::new().fill(SURFACE).inner_margin(16);
            e::TopBottomPanel::top("top")
                .exact_height(56.)
                .frame(
                    e::Frame::new()
                        .fill(SURFACE)
                        .inner_margin(e::Margin::symmetric(16, 10)),
                )
                .show(ctx, |ui| self.header(ui));
            e::TopBottomPanel::bottom("status")
                .exact_height(36.)
                .frame(
                    e::Frame::new()
                        .fill(SURFACE)
                        .inner_margin(e::Margin::symmetric(17, 8)),
                )
                .show(ctx, |ui| {
                    ui.horizontal(|ui| {
                        if let Some(version) = &self.updates.available {
                            if ui
                                .small_button(Text::new(format!("Update to {version}")).color(SUN))
                                .clicked()
                            {
                                (self.startup, self.startup_error) = Startup::detect();
                                self.dialog = true;
                            }
                        }
                        let message = if self.until > Instant::now() {
                            self.note.as_str()
                        } else if self.s != self.initial {
                            "Unsaved changes"
                        } else {
                            "Drop a GLB or photo here to import"
                        };
                        ui.label(
                            Text::new(message)
                                .color(if self.until > Instant::now() {
                                    CYAN
                                } else {
                                    MUTED
                                })
                                .size(12.),
                        );
                        ui.with_layout(e::Layout::right_to_left(e::Align::Center), |ui| {
                            let state = target_status(&self.status, self.monitor.as_deref())
                                .and_then(|m| m["state"].as_str())
                                .unwrap_or("unavailable")
                                .to_owned();
                            if matches!(state.as_str(), "playing" | "paused" | "hidden") {
                                for cmd in
                                    ["stop", if state == "paused" { "resume" } else { "pause" }]
                                {
                                    if ui.small_button(title(cmd)).clicked() {
                                        self.playback(cmd)
                                    }
                                }
                            }
                            ui.label(
                                Text::new(format!("{}   ·   {state}", self.monitor_label()))
                                    .size(12.)
                                    .color(MUTED),
                            );
                        });
                    });
                });
            e::SidePanel::left("library")
                .resizable(true)
                .width_range(196.0..=325.)
                .default_width(252.)
                .frame(shell)
                .show(ctx, |ui| {
                    if self.edit {
                        self.stack(ui)
                    } else {
                        self.browser(ui)
                    }
                });
            e::SidePanel::right("inspector")
                .resizable(true)
                .width_range(243.0..=370.)
                .default_width(276.)
                .frame(shell)
                .show(ctx, |ui| {
                    e::ScrollArea::vertical()
                        .auto_shrink([false, false])
                        .show(ui, |ui| self.inspect(ui));
                });
        }
        e::CentralPanel::default()
            .frame(
                e::Frame::new()
                    .fill(BASE)
                    .inner_margin(if self.full { 6 } else { 21 }),
            )
            .show(ctx, |ui| self.canvas(ui, frame));
        self.dialogs(ctx);

        let edited = match &draft {
            Some((old, initial)) => self.s != *old && self.initial == *initial,
            None => self.s != self.initial,
        };
        if edited && old_id == self.id && self.undo.len() == undo_len && self.redo.len() == redo_len
        {
            if !self.group {
                self.undo
                    .push(draft.map_or_else(|| self.initial.clone(), |(old, _)| old));
                if self.undo.len() > 80 {
                    self.undo.remove(0);
                }
                self.redo.clear();
            }
            self.group = ctx.input(|i| i.pointer.primary_down());
            ctx.request_repaint();
        }
        if !ctx.input(|i| i.pointer.primary_down()) {
            self.group = false
        }
        if self.focused {
            let deadline = if self.until > Instant::now() {
                self.next_status.min(self.until)
            } else {
                self.next_status
            };
            repaint_at(ctx, deadline);
        }
    }
    fn on_exit(&mut self, _: Option<&glow::Context>) {
        unsafe { editor_idle(0) };
        self.renderer = None;
    }
}
pub fn run(path: Option<PathBuf>) -> Result<()> {
    let pixels = image::load_from_memory(include_bytes!(concat!(env!("OUT_DIR"), "/atmos.png")))?
        .into_rgba8();
    let logo = image::imageops::thumbnail(&pixels, 56, 56);
    let icon = e::IconData {
        width: pixels.width(),
        height: pixels.height(),
        rgba: pixels.into_raw(),
    };
    let options = eframe::NativeOptions {
        viewport: e::ViewportBuilder::default()
            .with_title("Atmos")
            .with_icon(icon)
            .with_inner_size([1330., 850.])
            .with_min_inner_size([995., 650.])
            .with_drag_and_drop(true),
        renderer: eframe::Renderer::Glow,
        vsync: true,
        ..Default::default()
    };
    eframe::run_native(
        "Atmos",
        options,
        Box::new(move |cc| {
            crate::context::load();
            crate::context::check()?;
            let mut fonts = e::FontDefinitions::default();
            fonts.font_data.insert(
                "Inter".into(),
                e::FontData::from_static(include_bytes!("../../assets/fonts/Inter.ttf")).into(),
            );
            fonts
                .families
                .get_mut(&e::FontFamily::Proportional)
                .unwrap()
                .insert(0, "Inter".into());
            cc.egui_ctx.set_fonts(fonts);
            let mut style = e::Style {
                visuals: e::Visuals::dark(),
                ..Default::default()
            };
            style.visuals.panel_fill = BASE;
            style.visuals.window_fill = SURFACE;
            style.visuals.extreme_bg_color = BASE;
            style.visuals.selection.bg_fill = SELECTED;
            style.visuals.selection.stroke = e::Stroke::new(1.5f32, CYAN);
            style.visuals.widgets.inactive.bg_fill = Color::from_rgb(52, 61, 84);
            style.visuals.widgets.inactive.weak_bg_fill = Color::from_rgb(29, 36, 54);
            style.visuals.widgets.inactive.fg_stroke =
                e::Stroke::new(1.0f32, Color::from_gray(225));
            style.visuals.widgets.noninteractive.fg_stroke =
                e::Stroke::new(1.0f32, Color::from_gray(216));
            style.spacing.item_spacing = vec2(8., 7.);
            style.spacing.button_padding = vec2(10., 7.);
            style.spacing.interact_size = vec2(35., 22.);
            style
                .text_styles
                .insert(e::TextStyle::Body, e::FontId::proportional(14.));
            style
                .text_styles
                .insert(e::TextStyle::Button, e::FontId::proportional(13.5));
            for w in [
                &mut style.visuals.widgets.inactive,
                &mut style.visuals.widgets.active,
                &mut style.visuals.widgets.hovered,
                &mut style.visuals.widgets.noninteractive,
            ] {
                w.corner_radius = 7.into();
            }
            style.visuals.widgets.active.bg_fill = CYAN;
            style.visuals.widgets.hovered.bg_fill = Color::from_rgb(46, 70, 91);
            style.visuals.widgets.noninteractive.bg_stroke = e::Stroke::new(1.0f32, EDGE);
            style.visuals.widgets.hovered.weak_bg_fill = EDGE;
            style.visuals.widgets.active.weak_bg_fill = SELECTED;
            style.visuals.widgets.hovered.bg_stroke = e::Stroke::new(1.0f32, CYAN);
            style.visuals.slider_trailing_fill = true;
            cc.egui_ctx.set_theme(e::ThemePreference::Dark);
            cc.egui_ctx.set_style_of(e::Theme::Dark, style);
            let logo = cc.egui_ctx.load_texture(
                "Atmos",
                e::ColorImage::from_rgba_unmultiplied([56, 56], logo.as_raw()),
                e::TextureOptions::LINEAR,
            );
            Ok(Box::new(Studio::new(path, logo)))
        }),
    )
    .map_err(|e| anyhow::anyhow!("{e}"))
}
