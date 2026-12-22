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
    fn prepare_wallpaper(r: &RECT) -> HWND;
    fn reveal_wallpaper(win: HWND, r: &RECT) -> i32;
    fn check_desktop(win: HWND, r: &RECT) -> i32;
    fn detach(win: HWND);
    fn alive(win: HWND) -> i32;
    fn pump() -> i32;
    fn present_scaled(win: HWND, w: i32, h: i32, pixels: *const u8, dest: *const i32) -> i32;
    fn display_suspended() -> i32;
    fn on_battery() -> i32;
    fn tray_main(path: *const u16) -> i32;
    fn tray_stop();
    fn tray_command(paused: i32) -> i32;
    pub fn mark_editor();
    pub fn focus_editor() -> i32;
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
pub fn restore_saved(at_sign_in: bool) -> bool {
    // With nothing assigned, show the library so the user can choose a wallpaper.
    if !Session::load().active() {
        return false;
    }
    // The logon trigger can run before Explorer. Wait only while its
    // desktop is absent. The player keeps retrying if the host starts late.
    use windows_sys::{core::w, Win32::UI::WindowsAndMessaging::FindWindowW};
    let deadline = Instant::now() + Duration::from_secs(15);
    while at_sign_in
        && unsafe { FindWindowW(w!("Progman"), null()) }.is_null()
        && Instant::now() < deadline
    {
        thread::sleep(Duration::from_millis(100));
    }
    let restored = control("restore", "", None).is_ok();
    at_sign_in && restored && settings()["start_in_tray"].as_bool().unwrap_or(true)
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
    reveal_at: Option<Instant>,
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
            // Also destroy a withdrawn window if its parent changed.
            detach(self.hwnd)
        }
    }
}
impl Surface {
    fn matches(&self, screen: &Display) -> bool {
        // Adding a screen to the left or above can shift Explorer's origin,
        // moving a child window even when this monitor's rectangle is unchanged.
        self.screen.dimensions() == screen.dimensions()
            && unsafe { check_desktop(self.hwnd, &screen.rect) != 0 }
    }
    fn new(screen: Display, framing: Framing) -> Result<Self> {
        unsafe {
            let off = wglGetCurrentDC();
            let ctx = wglGetCurrentContext();
            let hwnd = prepare_wallpaper(&screen.rect);
            ensure!(!hwnd.is_null(), "Explorer's wallpaper layer is unavailable");
            let dc = GetDC(hwnd);
            if dc.is_null() {
                detach(hwnd);
                bail!("Wallpaper device context unavailable");
            }
            let mut surface = Self {
                hwnd,
                reveal_at: Some(Instant::now()),
                dc,
                ctx,
                off,
                direct: false,
                screen,
                buf: vec![],
                framing,
            };
            surface.direct = context::format(dc).is_ok() && wglMakeCurrent(dc, ctx) != 0;
            ensure!(wglMakeCurrent(off, ctx) != 0, "OpenGL context unavailable");
            Ok(surface)
        }
    }
    fn show(&mut self, target: Target) -> Result<()> {
        unsafe {
            if let Some(ready) = self.reveal_at {
                if Instant::now() < ready {
                    return Ok(());
                }
                ensure!(
                    reveal_wallpaper(self.hwnd, &self.screen.rect) != 0,
                    "Explorer's wallpaper layer changed"
                );
                self.reveal_at = None;
            }
            ensure!(alive(self.hwnd) != 0, "Wallpaper window lost");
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
            // Read only the visible pixels into one reusable buffer. GDI
            // scales and letterboxes them, without allocating a 4K CPU image.
            self.buf.resize((sw * sh * 4) as usize, 0);
            gl::BindFramebuffer(gl::READ_FRAMEBUFFER, target.fbo);
            gl::ReadPixels(
                x,
                y,
                sw,
                sh,
                gl::BGRA,
                gl::UNSIGNED_BYTE,
                self.buf.as_mut_ptr().cast(),
            );
            ensure!(
                present_scaled(
                    self.hwnd,
                    sw,
                    sh,
                    self.buf.as_ptr(),
                    layout.destination.as_ptr()
                ) != 0,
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
    fn new(d: Display, key: &str, prefs: &V, restoring: bool) -> Result<Self> {
        let s = read(key)?;
        let framing = d.framing(prefs);
        let mut surface = Surface::new(d, framing)?;
        // Keep restored children hidden while the shell settles on startup,
        // after an upgrade or when Explorer rebuilds the desktop.
        if restoring {
            surface.reveal_at = Some(Instant::now() + Duration::from_millis(500));
        }
        let mut renderer =
            Renderer::for_display(&s, framing, d.dimensions(), on(prefs, "low_impact"))?;
        let frame = renderer.frame(&s, 0.)?;
        if !restoring {
            surface.show(frame)?;
        }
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
    session: Session,
    screens: Vec<Display>,
    prefs: V,
    battery: bool,
}
impl Player {
    fn sync(&mut self) {
        self.screens = monitors();
        self.outputs.retain(|key, output| {
            let Some(screen) = self.screens.iter().find(|d| d.output_key() == *key) else {
                return false;
            };
            let surface = &mut output.surface;
            if !surface.matches(screen) {
                return false;
            }
            surface.screen = *screen;
            true
        });
        for screen in &self.screens {
            let key = screen.output_key();
            if self.outputs.contains_key(&key) {
                continue;
            }
            if let Some((scene, paused)) = self.session.assignment(&key) {
                if let Ok(mut output) = Output::new(*screen, scene, &self.prefs, true) {
                    output.paused = paused;
                    self.outputs.insert(key, output);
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
                r["render_width"] = json!(o.frame.w);
                r["render_height"] = json!(o.frame.h);
                ids.push(&o.key);
                if state == "stopped" || o.state() == "playing" || (o.hidden && state == "paused") {
                    state = o.state()
                }
            }
            rows.push(r)
        }
        json!({
            "state": state,
            "id": if ids.iter().all(|v| *v == ids[0]) { ids.first() } else { None },
            "monitors": rows,
            "fps": self.fps(),
            "low_impact": on(&self.prefs, "low_impact"),
            "on_battery": self.battery,
            "all_monitors": self.session.default.is_some(),
        })
    }
    fn fps(&self) -> u64 {
        frame_limit(&self.prefs, self.battery)
    }
    fn command(&mut self, cmd: &V) -> Result<V> {
        let action = cmd[0].as_str().context("Missing action")?;
        let key = cmd[1].as_str().unwrap_or("");
        let selected = cmd[3].as_str();
        ensure!(
            cmd[2].is_null() && cmd[3].is_null() || cmd[2] == 0 && selected.is_some(),
            "Please use the matching version of Studio or the CLI to select a monitor."
        );
        if selected.is_some() || matches!(action, "apply" | "limit_to_saved") {
            self.sync();
        }
        let targets = self
            .screens
            .iter()
            .filter(|d| monitor::matches_target(selected, d.primary != 0, d.identity))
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
            "restore" => self.sync(),
            "limit_to_saved" => {
                self.session.limit_to_saved(
                    self.screens
                        .iter()
                        .filter_map(|d| d.identity.map(Identity::key)),
                );
                self.outputs
                    .retain(|_, o| o.surface.screen.identity.is_some());
            }
            "apply" => {
                let mut staged = vec![];
                for d in targets {
                    staged.push((d.output_key(), Output::new(d, key, &self.prefs, false)?))
                }
                if selected.is_none() {
                    self.session.set_all(Some(key));
                }
                for (k, o) in staged {
                    if o.surface.screen.identity.is_some() {
                        self.session.set_screen(&k, Some(key));
                    }
                    self.outputs.insert(k, o);
                }
            }
            "refresh" => {
                let s = read(key)?;
                for o in self.outputs.values_mut().filter(|o| o.key == key) {
                    if world(&s).map(|l| &l["model"]) != world(&o.s).map(|l| &l["model"])
                        || s["aspect"] != o.s["aspect"]
                        || (on(&self.prefs, "low_impact") && moving(&s) != moving(&o.s))
                    {
                        o.renderer = Renderer::for_display(
                            &s,
                            o.surface.framing,
                            o.surface.screen.dimensions(),
                            on(&self.prefs, "low_impact"),
                        )?;
                    }
                    o.frame = o.renderer.frame(&s, o.time)?;
                    o.surface.show(o.frame)?;
                    o.s = s.clone();
                    o.due = Instant::now();
                }
            }
            "stop" => {
                if selected.is_none() {
                    self.session.set_all(None);
                    self.outputs.clear();
                } else {
                    for d in targets {
                        let k = d.output_key();
                        self.session.set_screen(&k, None);
                        self.outputs.remove(&k);
                    }
                }
            }
            "pause" | "resume" => {
                let paused = action == "pause";
                for d in targets {
                    let k = d.output_key();
                    if d.identity.is_some() {
                        self.session.set_paused(&k, paused);
                    }
                    if let Some(o) = self.outputs.get_mut(&k) {
                        o.paused = paused;
                        o.due = Instant::now()
                    }
                }
            }
            "configure" => {
                let old_impact = on(&self.prefs, "low_impact");
                self.prefs = settings();
                let low_impact = on(&self.prefs, "low_impact");
                for o in self.outputs.values_mut() {
                    let screen = o.surface.screen;
                    let framing = screen.framing(&self.prefs);
                    let rebuild = framing.fill != o.surface.framing.fill
                        || (old_impact != low_impact
                            && (world(&o.s).is_some()
                                || framing.render_size(&o.s, screen.dimensions(), low_impact)
                                    != framing.render_size(&o.s, screen.dimensions(), old_impact)));
                    if rebuild || framing != o.surface.framing {
                        if rebuild {
                            let mut renderer = Renderer::for_display(
                                &o.s,
                                framing,
                                screen.dimensions(),
                                low_impact,
                            )?;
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
        if matches!(
            action,
            "apply" | "stop" | "pause" | "resume" | "limit_to_saved"
        ) {
            self.session
                .save()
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
                        battery: unsafe { on_battery() != 0 },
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
                        // Keep the editor and other applications ahead of the player.
                        .creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW
                            | windows_sys::Win32::System::Threading::BELOW_NORMAL_PRIORITY_CLASS)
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
    // A first targeted apply after quitting must preserve every other screen,
    // including attached ones and any exceptions to an all-monitors default.
    let mut player = Player {
        session: Session::load(),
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
    let mut guard = last;
    loop {
        let event = unsafe { pump() };
        let now = Instant::now();
        let dt = now.duration_since(last).as_secs_f64().min(0.25);
        last = now;
        let suspended = unsafe { display_suspended() != 0 };
        if !suspended && (now >= check || event == 2) {
            player.battery = unsafe { on_battery() != 0 };
            player.sync();
            check = now + Duration::from_secs(2)
        }
        // Safety is independent of playback, manual pause and auto-pause.
        // Dropping an unsafe surface keeps its assignment for the next sync.
        if now >= guard || event == 2 {
            player
                .outputs
                .retain(|_, o| o.surface.matches(&o.surface.screen));
            guard = now + Duration::from_millis(250);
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
        let render_start = Instant::now();
        let mut wake = guard;
        let mut rendered = false;
        for o in player.outputs.values_mut() {
            let was_hidden = o.hidden;
            if suspended || now >= cover {
                o.hidden = suspended
                    || (on(&player.prefs, "auto_pause")
                        && unsafe { covered(o.surface.hwnd, &o.surface.screen.rect) != 0 });
            }
            if o.hidden {
                continue;
            }
            if let Some(ready) = o.surface.reveal_at {
                if ready > now {
                    wake = wake.min(ready);
                    continue;
                }
            }
            let mut repaint = o.surface.reveal_at.is_some()
                || was_hidden
                || event != 0
                || o.again.is_some_and(|t| t <= now);
            if o.again.is_some_and(|t| t <= now) {
                o.again = if o.mounted {
                    None
                } else {
                    Some(now + Duration::from_secs(2))
                };
                o.mounted = true;
            }
            if !o.paused {
                if !was_hidden {
                    o.time += dt;
                }
                if now >= o.due {
                    o.frame = o.renderer.frame(&o.s, o.time)?;
                    rendered = true;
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
            if repaint {
                if let Err(e) = o.surface.show(o.frame) {
                    eprintln!("{e}");
                    check = now
                }
            }
        }
        if now >= cover {
            cover = now + Duration::from_millis(500)
        }
        // Never run flat out trying to catch up on a slow GPU or driver.
        // Budget across all outputs, keeping commands able to wake the player.
        if rendered && on(&player.prefs, "low_impact") {
            let finished = Instant::now();
            let rest = (finished - render_start).min(Duration::from_millis(200));
            wake = wake.max(finished + rest);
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
                if !player.session.active() {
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
