# Atmos 0.4.13 · native Windows preview

See [START HERE](START%20HERE.txt) for setup and Studio controls and [AGENTS.md](AGENTS.md) for automation. Quit any previous player before starting this one. Use **Save as a new copy** to keep the original wallpaper intact. Both editions use the same library. Set `ATMOS_HOME` to a separate directory to isolate experiments.

The Rust editor uses egui and OpenGL. A separate process owns the desktop surfaces, tray and local control pipe. Closing Studio releases its preview and UI resources. Each display has its own scene, pause state, fit mode and zoom. The default Fit preserves the full frame. Projections with a volumetric sky (versions 3 and 4) render additional sky and precipitation above the camera on taller screens, up to 40% more height. Other aspect mismatches may leave black bars. Fill crops the scene to the display. Atmos renders offscreen on the GPU and copies the visible pixels into a reusable bitmap. GDI presents it inside Explorer, keeping monitor-sized OpenGL swaps off the desktop. The player can pause covered displays and reuse static frames. A clock alone schedules updates at minute boundaries.

The camera projection path retains the existing simulation kernels in C and GLSL shaders. The Windows shell helpers are also compiled from C. This keeps the scene assets and shader inputs compatible. The native player caps the internal 3D render at 2560 pixels on the longest side and 3,686,400 pixels in total, then scales to the monitor. Studio uses a smaller live preview. GPU overlays and the native Koi Pond effect can differ from the classic GTK edition. Third-party Python layers are unsupported. Files using those layers remain on disk for the classic app.

## Playback and power use

The default frame limit is 60 FPS. **Settings → Playback → Save power behind other apps** is enabled by default. The active app lowers the limit to 10 FPS on each monitor it partly covers. A maximized or fullscreen app pauses animation on the display it covers. Transparent overlays and utility windows are ignored. Studio pauses its preview when you switch apps. Locking Windows or turning the screen off suspends the player independently of these settings.

For longer battery life, **Low impact** caps animated desktops at about two million pixels per display, 15 FPS on external power and 10 FPS on battery. Lower frame limits still apply. Still scenes and PNG exports keep their usual resolution. Upgrades preserve saved choices. To use 60 FPS, turn off **Low impact** and select **60**.

Run `atmos-cli.exe status` to check each monitor. The state `hidden` means the player is waiting for the display to become visible. The state `paused` means you need to choose **Resume**. The `target_fps` field shows the current animation limit, with zero for suspended or static scenes. Compare `rendered_frames` across two samples to measure newly rendered frames. Repainting the cached image leaves this counter unchanged.

## Desktop window placement

Atmos creates a disabled, click-through child of Explorer's desktop and keeps it hidden during setup. It verifies the shell process, icon view, screen bounds and window order before showing the child. Restored wallpapers wait at least half a second and are checked again before they appear. A separate check continues during playback and manual pauses, even with auto-pause disabled.

If Explorer replaces the icon view, the child loses its parent or the desktop moves above a taskbar or app, Atmos withdraws its own window. Windows foreground and window-order events trigger safety checks, with a periodic check for missed events. The player reconnects to a safe desktop using the cached frame and saved pause state. It never moves another app’s windows. If the shell layout is unsupported, the original desktop remains visible.

## Illustrated landscapes

Open **Ember Cape**, **Last Train** or **Far Side** and try **Quick controls**. Studio offers per-effect switches, playback speed and wind settings. Each landscape uses a shader calibrated to its own bundled image. The desktop draws it directly on the GPU. A saved copy retains its switches.

## Monitor identity
Studio starts with **Primary monitor** selected. Each Apply uses the current Windows primary display and remembers its identity. Changing the primary display later leaves the wallpaper on the original screen. To target another screen, use **Identify displays** and select its number. Studio follows the selected ID and shows **Disconnected** when it disappears. A different display with the same number gets no individual assignment.

**All monitors** replaces individual assignments and sets a default for future connections. Choose **Settings → Desktop → Use saved monitors only** to remove that default while keeping saved assignments and currently identified screens. The CLI and MCP still target all monitors when no monitor is specified. For one display, the CLI resolves its current number to an ID before applying changes.

The `identity_source` field in `atmos-cli.exe status` shows `serial` for a hash of EDID manufacturer, product and serial information, or `interface` for a hash of the Windows monitor interface path when a usable serial is absent. The latter can change when switching ports. If two screens report the same identity at different times, they can be indistinguishable. Missing IDs and simultaneous collisions show `unavailable` and disable individual targeting. Raw serials stay out of the library.

Upgrading from 0.4.5 may require reapplying wallpaper and framing once on displays with serials. Atmos avoids guessing which physical screen owned an old connection-based assignment.

## Windows sign-in
In Settings, enable **Start Atmos with Windows** and choose a startup method.

- **Normal** (default) adds a shortcut to your Windows Startup folder.
- **Fast** uses a Task Scheduler logon trigger for your account. It runs with standard permissions, including on battery, and requests no delay. Windows controls the actual timing. If policy prevents registration, Atmos keeps the normal shortcut.

Atmos waits for Explorer at sign-in and retries attaching if the desktop is still loading. Switching methods replaces the previous registration. Disable startup before moving or deleting the app to remove this installation’s registration.

The app remembers applied assignments and manual pauses in `playback.json` under the library folder. **Start in the system tray** is on by default. Turn it off to also open Studio. With no assignments, the library opens. Stop forgets the targeted wallpaper. Quitting from the tray keeps it for the next normal launch or startup at sign-in.

The desktop shortcut uses the bundled multi-resolution `assets/atmos.ico` from the same artwork as the running window. Opening Studio updates existing Atmos desktop links targeting this installation. Settings can also create the shortcut.

## In-app updates

Save your edits and choose **Settings → Check for updates → Download and install**. Atmos closes Studio and the tray player. Once Windows Installer finishes the update, the installed copy opens Studio and restores saved monitor assignments and manual pauses. This also works when starting the update from a portable copy. The **Start in the system tray** preference applies only at sign-in.

## Build and verify

Build from this directory in a checkout containing the parent assets, examples, shaders and packaging sources. On Linux the Windows release script requires Rust with the Windows GNU target, MinGW-w64 (including windres), Python 3.11 or newer for build checks, ImageMagick, zip and unzip.

```sh
rustup target add x86_64-pc-windows-gnu
./release.sh
```

The script packages a fixed list of starter assets and executables in `../dist/Atmos-0.4.13-rust-preview-windows-x64.zip`. It does not package the local library. To also create the Windows installer, install `wixl` and run `./release.sh --msi`. The MSI installs Atmos under Program Files and adds a Start menu shortcut. Quit the tray player and turn off automatic startup in Settings before uninstalling.

The Linux build of this Rust project supports CLI rendering and tests. Desktop playback and the native editor require Windows. The [GTK edition](../README.md#install-atmos) supports desktop playback on Linux with X11.

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo clippy --locked --target x86_64-pc-windows-gnu --all-targets -- -D warnings
cargo test --locked --release -- --include-ignored
```

The full test run needs EGL and an OpenGL 3.3 context. For a local rendering benchmark, run these commands from the extracted Windows folder in PowerShell.

```powershell
.\atmos-cli.exe benchmark last-train --width 1920 --height 1080 --frames 180
.\atmos-cli.exe benchmark last-train --width 1920 --height 1080 --frames 180 --readback
```

Each run warms up for eight frames, advances scene time at 60 FPS and reports the frame budget and average render time. Use `--fps 30` to simulate a different rate. The second command includes a GPU-to-CPU copy. Neither measures Explorer presentation, power draw or the cost of keeping the editor open.
