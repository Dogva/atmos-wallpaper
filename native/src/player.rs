// The editor can exit completely. A separate Rust process owns the wallpaper
// windows, shared WGL context, frame scheduler, local command pipe and tray.
use crate::{
    context,
    framing::Framing,
    gpu::Target,
    library::*,
    monitor::{self, Identity},
    renderer::Renderer,
    session::Session,
};
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value as V};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    ffi::OsStr,
    fs::{File, OpenOptions},
    io::{BufRead, BufReader, Read, Write},
    os::windows::{ffi::OsStrExt, io::FromRawHandle, process::CommandExt},
    process::{Command, Stdio},
    ptr::{null, null_mut},
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};
use windows_sys::Win32::{
    Foundation::*,
    Graphics::{Gdi::*, OpenGL::*},
    Storage::FileSystem::*,
    System::Pipes::*,
};
pub fn wide(s: impl AsRef<OsStr>) -> Vec<u16> {
    s.as_ref().encode_wide().chain([0]).collect()
}
pub fn error(msg: &str) {
    unsafe {
        windows_sys::Win32::UI::WindowsAndMessaging::MessageBoxW(
            null_mut(),
            wide(msg).as_ptr(),
            wide("Atmos").as_ptr(),
            16,
        );
    }
}
#[repr(C)]
#[derive(Clone, Copy)]
struct RawDisplay {
    rect: RECT,
    number: i32,
    primary: i32,
    device: [u16; 128],
}
#[derive(Clone, Copy)]
struct Display {
    rect: RECT,
    number: i32,
    primary: i32,
    identity: Option<Identity>,
}
impl Display {
    // Unidentified screens can participate in explicit "All monitors" playback
    // only. These temporary window slots never become assignments.
    fn output_key(&self) -> String {
        self.identity
            .map(Identity::key)
            .unwrap_or_else(|| format!("temporary-{}", self.number))
    }
    fn framing(&self, prefs: &V) -> Framing {
        Framing::from_settings(&prefs["framing"][self.output_key()])
    }
    fn dimensions(&self) -> (i32, i32) {
        (
            self.rect.right - self.rect.left,
            self.rect.bottom - self.rect.top,
        )
    }
}
extern "C" {
    fn displays(out: *mut RawDisplay, n: i32) -> i32;
    fn monitor_edid(path: *const u16, base: *mut u8) -> i32;
    fn covered(win: HWND, r: &RECT) -> i32;
    fn attach(r: &RECT) -> HWND;
    fn detach(win: HWND);
    fn alive(win: HWND) -> i32;
    fn pump() -> i32;
    fn present(win: HWND, w: i32, h: i32, pixels: *const u8) -> i32;
    fn tray_main(path: *const u16) -> i32;
    fn tray_stop();
    fn tray_command(paused: i32) -> i32;
    pub fn mark_editor();
    fn drift_link(path: *const u16, icon: *const u16, action: i32) -> i32;
    fn identify_display(r: &RECT, n: i32);
}
pub fn identify() {
    for d in monitors() {
        unsafe { identify_display(&d.rect, d.number) }
    }
}
// The action values match enum LinkAction in packaging/desktop.c.
#[repr(i32)]
enum LinkAction {
    CreateDesktop,
    RefreshDesktop,
    CheckStartup,
    EnableStartup,
    DisableStartup,
}
fn shell_link(action: LinkAction) -> Result<i32> {
    let path = std::env::current_exe()?;
    let file = path.with_file_name("assets").join("atmos.ico");
    let icon = wide(if file.is_file() { &file } else { &path });
    let exe = wide(&path);
    Ok(unsafe { drift_link(exe.as_ptr(), icon.as_ptr(), action as _) })
}
pub fn refresh_shortcuts() {
    let _ = shell_link(LinkAction::RefreshDesktop);
}
pub fn create_shortcut() -> Result<()> {
    let result = shell_link(LinkAction::CreateDesktop)?;
    ensure!(
        result != 2,
        "Atmos.lnk points elsewhere and was left unchanged"
    );
    ensure!(result == 1, "Could not save the desktop shortcut");
    Ok(())
}
pub fn normal_startup() -> bool {
    shell_link(LinkAction::CheckStartup).ok() == Some(1)
}
pub fn set_normal_startup(enabled: bool) -> Result<()> {
    let result = shell_link(if enabled {
        LinkAction::EnableStartup
    } else {
        LinkAction::DisableStartup
    })?;
    ensure!(
        result != 2,
        "Another shortcut already uses the Atmos startup name"
    );
    ensure!(result == 1, "Could not update the Windows Startup folder");
    Ok(())
}
pub fn restore_at_sign_in() -> bool {
    // With nothing assigned, show the library so the user can choose a wallpaper.
    if !Session::load().active() {
        return false;
    }
    // The logon trigger can run before Explorer. Wait only while its
    // desktop is absent. The player keeps retrying if the host starts late.
    use windows_sys::{core::w, Win32::UI::WindowsAndMessaging::FindWindowW};
    let deadline = Instant::now() + Duration::from_secs(15);
    while unsafe { FindWindowW(w!("Progman"), null()) }.is_null() && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(100));
    }
    let restored = control("restore", "", None).is_ok();
    restored && settings()["start_in_tray"].as_bool().unwrap_or(true)
}
fn monitors() -> Vec<Display> {
    let mut buf: [RawDisplay; 32] = unsafe { std::mem::zeroed() };
    let len = unsafe { displays(buf.as_mut_ptr(), 32) } as usize;
    let raw = &buf[..len];
    let ids: Vec<_> = raw
        .iter()
        .map(|d| {
            let path =
                String::from_utf16(&d.device[..d.device.iter().position(|c| *c == 0)?]).ok()?;
            let mut edid = [0; 128];
            unsafe {
                monitor_edid(d.device.as_ptr(), edid.as_mut_ptr());
            }
            Identity::read(&path, &edid)
        })
        .collect();
    let mut list: Vec<_> = raw
        .iter()
        .enumerate()
        .map(|(i, d)| Display {
            rect: d.rect,
            number: d.number,
            primary: d.primary,
            identity: monitor::unique(&ids, i),
        })
        .collect();
    for i in 0..len {
        if list[i].number < 1 || list[..i].iter().any(|d| d.number == list[i].number) {
            list[i].number = (1..=32)
                .find(|n| list.iter().all(|d| d.number != *n))
                .unwrap_or(i as i32 + 1)
        }
    }
    list.sort_by_key(|d| d.number);
    list
}
struct Surface {
    hwnd: HWND,
    dc: HDC,
    ctx: HGLRC,
    off: HDC,
    direct: bool,
    screen: Display,
    buf: Vec<u8>,
    framing: Framing,
}
impl Drop for Surface {
    fn drop(&mut self) {
        unsafe {
            wglMakeCurrent(self.off, self.ctx);
            ReleaseDC(self.hwnd, self.dc);
            if alive(self.hwnd) != 0 {
                detach(self.hwnd)
            }
        }
    }
}
impl Surface {
    fn new(screen: Display, framing: Framing) -> Result<Self> {
        unsafe {
            let off = wglGetCurrentDC();
            let ctx = wglGetCurrentContext();
            let hwnd = attach(&screen.rect);
            ensure!(!hwnd.is_null(), "Cannot find Explorer's wallpaper surface");
            let dc = GetDC(hwnd);
            let direct = context::format(dc).is_ok() && wglMakeCurrent(dc, ctx) != 0;
            ensure!(wglMakeCurrent(off, ctx) != 0, "OpenGL context unavailable");
            Ok(Self {
                hwnd,
                dc,
                ctx,
                off,
                direct,
                screen,
                buf: vec![],
                framing,
            })
        }
    }
    fn show(&mut self, target: Target) -> Result<()> {
        unsafe {
            let (w, h) = self.screen.dimensions();
            let layout = self.framing.placement((target.w, target.h), (w, h));
            if self.direct {
                if wglMakeCurrent(self.dc, self.ctx) != 0 {
                    target.present((w, h), &layout);
                    self.direct = SwapBuffers(self.dc) != 0;
                } else {
                    self.direct = false
                }
                ensure!(wglMakeCurrent(self.off, self.ctx) != 0, "GPU context lost");
                if self.direct {
                    return Ok(());
                }
            }
            // Driver fallback for Explorer surfaces that reject accelerated pixel formats.
            let [x, y, sw, sh] = layout.source;
            if (sw, sh) == (w, h) && layout.destination == [0, 0, w, h] {
                self.buf.resize((w * h * 4) as usize, 0);
                gl::BindFramebuffer(gl::READ_FRAMEBUFFER, target.fbo);
                gl::ReadPixels(
                    x,
                    y,
                    w,
                    h,
                    gl::BGRA,
                    gl::UNSIGNED_BYTE,
                    self.buf.as_mut_ptr().cast(),
                );
            } else {
                let image = image::RgbaImage::from_raw(target.w as _, target.h as _, target.read())
                    .unwrap();
                self.buf = layout.compose(image, (w, h)).into_raw();
                for p in self.buf.as_chunks_mut::<4>().0 {
                    p.swap(0, 2);
                }
            }
            ensure!(
                present(self.hwnd, w, h, self.buf.as_ptr()) != 0,
                "Explorer surface lost"
            );
            Ok(())
        }
    }
}
struct Output {
    key: String,
    s: V,
    renderer: Renderer,
    frame: Target,
    surface: Surface,
    paused: bool,
    hidden: bool,
    time: f64,
    due: Instant,
    again: Option<Instant>,
    mounted: bool,
}
impl Output {
    fn new(d: Display, key: &str, prefs: &V) -> Result<Self> {
        let s = read(key)?;
        let framing = d.framing(prefs);
        let mut renderer = Renderer::for_display(&s, framing, d.dimensions())?;
        let frame = renderer.frame(&s, 0.)?;
        let mut surface = Surface::new(d, framing)?;
        surface.show(frame)?;
        Ok(Self {
            key: key.into(),
            s,
            renderer,
            frame,
            surface,
            paused: false,
            hidden: false,
            time: 0.,
            due: Instant::now(),
            again: Some(Instant::now() + Duration::from_millis(180)),
            mounted: false,
        })
    }
    fn state(&self) -> &str {
        if self.paused {
            "paused"
        } else if self.hidden {
            "hidden"
        } else {
            "playing"
        }
    }
}
#[derive(Default)]
struct Player {
    outputs: HashMap<String, Output>,
    pending: HashMap<String, (String, bool)>,
    screens: Vec<Display>,
    default: Option<String>,
    prefs: V,
}
impl Player {
    fn save_session(&self) -> Result<()> {
        let mut displays = self.pending.clone();
        displays.extend(
            self.outputs
                .iter()
                .filter(|(_, o)| o.surface.screen.identity.is_some())
                .map(|(key, o)| (key.clone(), (o.key.clone(), o.paused))),
        );
        Session {
            default: self.default.clone(),
            displays,
        }
        .save()
    }
    fn sync(&mut self) {
        self.screens = monitors();
        self.outputs.retain(|k, o| {
            if let Some(d) = self.screens.iter().find(|d| d.output_key() == *k) {
                let r = o.surface.screen.rect;
                if d.rect.left == r.left
                    && d.rect.top == r.top
                    && d.dimensions() == o.surface.screen.dimensions()
                    && unsafe { alive(o.surface.hwnd) != 0 }
                {
                    return true;
                }
            }
            if o.surface.screen.identity.is_some() {
                self.pending.insert(k.clone(), (o.key.clone(), o.paused));
            }
            false
        });
        for d in &self.screens {
            let k = d.output_key();
            if self.outputs.contains_key(&k) {
                continue;
            }
            if let Some((key, paused)) = self
                .pending
                .get(&k)
                .cloned()
                .or_else(|| self.default.clone().map(|k| (k, false)))
            {
                if !key.is_empty() {
                    if let Ok(mut o) = Output::new(*d, &key, &self.prefs) {
                        o.paused = paused;
                        self.outputs.insert(k.clone(), o);
                        self.pending.remove(&k);
                    }
                }
            }
        }
    }
    fn status(&self) -> V {
        let mut rows = vec![];
        let mut state = "stopped";
        let mut ids = vec![];
        for d in &self.screens {
            let (w, h) = d.dimensions();
            let mut r = json!({"number":d.number,"primary":d.primary!=0,"width":w,"height":h,"x":d.rect.left,"y":d.rect.top,"state":"stopped","id":null});
            let framing = d.framing(&self.prefs);
            r["display_key"] = json!(d.identity.map(Identity::key));
            r["identity_source"] = json!(match d.identity {
                Some(Identity::Serial(_)) => "serial",
                Some(Identity::Interface(_)) => "interface",
                None => "unavailable",
            });
            r["fit"] = json!(if framing.fill { "fill" } else { "fit" });
            r["zoom"] = json!(framing.zoom);
            if let Some(o) = self.outputs.get(&d.output_key()) {
                r["id"] = json!(o.key);
                r["state"] = json!(o.state());
                r["presentation"] = json!(if o.surface.direct { "gpu" } else { "gdi" });
                ids.push(&o.key);
                if state == "stopped" || o.state() == "playing" || (o.hidden && state == "paused") {
                    state = o.state()
                }
            }
            rows.push(r)
        }
        json!({"state":state,"id":if ids.iter().all(|v|*v==ids[0]){ids.first()}else{None},"monitors":rows,"fps":self.fps()})
    }
    fn fps(&self) -> u64 {
        self.prefs["fps"].as_u64().unwrap_or(24).clamp(1, 60)
    }
    fn command(&mut self, cmd: &V) -> Result<V> {
        let action = cmd[0].as_str().context("Missing action")?;
        let key = cmd[1].as_str().unwrap_or("");
        let selected = cmd[3].as_str();
        ensure!(
            cmd[2].is_null() && cmd[3].is_null() || cmd[2] == 0 && selected.is_some(),
            "Please use the matching version of Studio or the CLI to select a monitor."
        );
        if selected.is_some() || action == "apply" {
            self.sync();
        }
        let targets = self
            .screens
            .iter()
            .filter(|d| selected.is_none_or(|key| d.identity.is_some_and(|id| id.key() == key)))
            .copied()
            .collect::<Vec<_>>();
        ensure!(
            selected.is_none() || targets.len() == 1,
            "Selected monitor disconnected or has no unique ID. Choose a connected monitor."
        );
        ensure!(
            action != "apply" || !targets.is_empty(),
            "No connected monitors"
        );
        match action {
            "restore" => {
                if self.outputs.is_empty() && self.pending.is_empty() {
                    let saved = Session::load();
                    self.default = saved.default;
                    self.pending = saved.displays;
                    self.sync();
                }
            }
            "apply" => {
                let mut staged = vec![];
                for d in targets {
                    staged.push((d.output_key(), Output::new(d, key, &self.prefs)?))
                }
                if selected.is_none() {
                    self.default = Some(key.to_string());
                    self.pending.clear()
                } else if self.outputs.is_empty()
                    && self.pending.is_empty()
                    && self.default.is_none()
                {
                    // Applying to the laptop after a manual restart at work
                    // must not erase assignments for disconnected home displays.
                    self.pending = Session::load().displays;
                    for d in &self.screens {
                        self.pending.remove(&d.output_key());
                    }
                }
                for (k, o) in staged {
                    self.pending.remove(&k);
                    self.outputs.insert(k, o);
                }
            }
            "refresh" => {
                let s = read(key)?;
                for o in self.outputs.values_mut().filter(|o| o.key == key) {
                    if world(&s).map(|l| &l["model"]) != world(&o.s).map(|l| &l["model"])
                        || s["aspect"] != o.s["aspect"]
                    {
                        o.renderer = Renderer::for_display(
                            &s,
                            o.surface.framing,
                            o.surface.screen.dimensions(),
                        )?;
                    }
                    o.frame = o.renderer.frame(&s, o.time)?;
                    o.surface.show(o.frame)?;
                    o.s = s.clone();
                    o.due = Instant::now();
                }
            }
            "stop" => {
                for d in targets {
                    self.outputs.remove(&d.output_key());
                    if d.identity.is_some() {
                        self.pending.insert(d.output_key(), (String::new(), false));
                    }
                }
                if selected.is_none()
                    || (self.outputs.is_empty()
                        && self.pending.values().all(|(id, _)| id.is_empty()))
                {
                    self.default = None;
                    self.pending.clear()
                }
            }
            "pause" | "resume" => {
                for d in targets {
                    if let Some(o) = self.outputs.get_mut(&d.output_key()) {
                        o.paused = action == "pause";
                        o.due = Instant::now()
                    }
                }
            }
            "configure" => {
                self.prefs = settings();
                for o in self.outputs.values_mut() {
                    let screen = o.surface.screen;
                    let framing = screen.framing(&self.prefs);
                    if framing != o.surface.framing {
                        if framing.fill != o.surface.framing.fill {
                            let mut renderer =
                                Renderer::for_display(&o.s, framing, screen.dimensions())?;
                            o.frame = renderer.frame(&o.s, o.time)?;
                            o.renderer = renderer;
                        }
                        o.surface.framing = framing;
                        o.surface.show(o.frame)?;
                    }
                    o.due = Instant::now()
                }
            }
            "status" => {}
            _ => bail!("Unknown playback command"),
        }
        if matches!(action, "apply" | "stop" | "pause" | "resume") {
            self.save_session()
                .context("Could not remember wallpaper assignments")?;
        }
        Ok(self.status())
    }
}
fn pipe() -> String {
    format!(
        r"\\.\pipe\AtmosRust-{:x}",
        Sha256::digest(home().to_string_lossy().to_lowercase())
    )
}
type Request = (V, mpsc::Sender<V>);
fn listen(tx: mpsc::Sender<Request>) -> Result<()> {
    let name = wide(pipe());
    let handle = unsafe {
        CreateNamedPipeW(
            name.as_ptr(),
            PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE,
            PIPE_REJECT_REMOTE_CLIENTS,
            1,
            65536,
            4096,
            1000,
            null(),
        )
    };
    ensure!(
        handle != INVALID_HANDLE_VALUE,
        "Another Rust player is running"
    );
    let mut file = unsafe { File::from_raw_handle(handle) };
    loop {
        unsafe {
            if ConnectNamedPipe(handle, null_mut()) == 0 && GetLastError() != ERROR_PIPE_CONNECTED {
                DisconnectNamedPipe(handle);
                continue;
            }
        }
        let mut line = String::new();
        let mut reply = json!({"error":"Invalid command"});
        if BufReader::new((&file).take(4096))
            .read_line(&mut line)
            .is_ok()
        {
            if let Ok(q) = serde_json::from_str(&line) {
                let (a, b) = mpsc::channel();
                tx.send((q, a))?;
                reply = b.recv()?;
            }
        }
        let _ = writeln!(file, "{reply}");
        unsafe {
            FlushFileBuffers(handle);
            DisconnectNamedPipe(handle);
        }
    }
}
pub fn control(action: &str, id: &str, monitor: Option<i32>) -> Result<V> {
    // Resolve CLI numbers before starting or contacting the player. A dock
    // change in between cannot redirect a command to the new occupant.
    let selected = monitor
        .map(|n| {
            monitors()
                .into_iter()
                .find(|d| d.number == n)
                .and_then(|d| d.identity)
                .map(Identity::key)
                .context("Monitor unavailable or has no unique ID")
        })
        .transpose()?;
    control_selected(action, id, selected.as_deref())
}
pub fn control_selected(action: &str, id: &str, selected: Option<&str>) -> Result<V> {
    // A previous player ignores the fourth field. Give it an impossible
    // target (0) so it cannot mistake a targeted command for All monitors.
    let monitor = selected.map(|_| 0);
    let mut started = false;
    let path = pipe();
    for _ in 0..300 {
        match OpenOptions::new().read(true).write(true).open(&path) {
            Ok(mut file) => {
                writeln!(file, "{}", json!([action, id, monitor, selected]))?;
                let mut line = String::new();
                BufReader::new(file.take(65536)).read_line(&mut line)?;
                let s: V = serde_json::from_str(&line)?;
                if let Some(e) = s["error"].as_str() {
                    bail!("{e}")
                }
                return Ok(s);
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                if !matches!(action, "apply" | "restore") {
                    return Ok(Player {
                        screens: monitors(),
                        prefs: settings(),
                        ..Default::default()
                    }
                    .status());
                }
                if !started {
                    std::fs::create_dir_all(home())?;
                    let log = File::create(home().join("rust-player.log"))?;
                    Command::new(std::env::current_exe()?)
                        .arg("_player")
                        .stdin(Stdio::null())
                        .stdout(Stdio::null())
                        .stderr(log)
                        .creation_flags(0x08000000)
                        .spawn()?;
                    started = true
                }
            }
            Err(e) if e.raw_os_error() == Some(ERROR_PIPE_BUSY as _) => {}
            Err(e) => return Err(e.into()),
        }
        thread::sleep(Duration::from_millis(25));
    }
    bail!("Player failed to start. See rust-player.log")
}
pub fn serve() -> Result<()> {
    context::init()?;
    let mut player = Player {
        prefs: settings(),
        screens: monitors(),
        ..Default::default()
    };
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        if let Err(e) = listen(tx) {
            eprintln!("{e}")
        }
    });
    let exe = wide(std::env::current_exe()?);
    thread::spawn(move || unsafe { tray_main(exe.as_ptr()) });
    let mut last = Instant::now();
    let mut check = last;
    let mut cover = last;
    loop {
        let event = unsafe { pump() };
        let now = Instant::now();
        let dt = now.duration_since(last).as_secs_f64().min(0.25);
        last = now;
        if now >= check || event == 2 {
            player.sync();
            check = now + Duration::from_secs(2)
        }
        let paused = player.outputs.values().all(|o| o.paused);
        match unsafe { tray_command(paused as _) } {
            2 => {
                player.command(&json!(["pause"]))?;
            }
            3 => {
                player.command(&json!(["resume"]))?;
            }
            4 => break,
            _ => {}
        }
        let fps = player.fps();
        let mut wake = now + Duration::from_millis(150);
        for o in player.outputs.values_mut() {
            if now >= cover {
                o.hidden = on(&player.prefs, "auto_pause")
                    && unsafe { covered(o.surface.hwnd, &o.surface.screen.rect) != 0 }
            }
            let mut repaint = event != 0 || o.again.is_some_and(|t| t <= now);
            if o.again.is_some_and(|t| t <= now) {
                o.again = if o.mounted {
                    None
                } else {
                    Some(now + Duration::from_secs(2))
                };
                o.mounted = true;
            }
            if !o.paused && !o.hidden {
                o.time += dt;
                if now >= o.due {
                    o.frame = o.renderer.frame(&o.s, o.time)?;
                    repaint = true;
                    o.due = if moving(&o.s) {
                        now + Duration::from_secs_f64(1. / fps as f64)
                    } else if clock_visible(&o.s) {
                        Instant::now() + until_next_minute()
                    } else {
                        now + Duration::from_secs(86400)
                    };
                }
                wake = wake.min(o.due);
            }
            if repaint && unsafe { alive(o.surface.hwnd) != 0 } {
                if let Err(e) = o.surface.show(o.frame) {
                    eprintln!("{e}");
                    check = now
                }
            }
        }
        if now >= cover {
            cover = now + Duration::from_millis(300)
        }
        match rx.recv_timeout(wake.saturating_duration_since(Instant::now())) {
            Ok((q, reply)) => {
                if q[0] == "quit_for_update" {
                    // Like Quit in the tray, leave saved monitor assignments intact.
                    let _ = reply.send(player.status());
                    break;
                }
                let r = player
                    .command(&q)
                    .unwrap_or_else(|e| json!({"error":format!("{e:#}")}));
                let _ = reply.send(r);
                if player.outputs.is_empty()
                    && player.default.is_none()
                    && player.pending.values().all(|(key, _)| key.is_empty())
                {
                    thread::sleep(Duration::from_millis(100));
                    break;
                }
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
            _ => {}
        }
    }
    unsafe { tray_stop() }
    thread::sleep(Duration::from_millis(230));
    Ok(())
}
