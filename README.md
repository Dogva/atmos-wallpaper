<img src="assets/atmos.svg" width="84" alt="">

# Atmos

A live wallpaper editor and player for Windows and Linux. Animate photos and 3D scenes with wind, rain, lighting and custom simulations.

## Install Atmos

Open the [latest release](https://github.com/Dogva/atmos-wallpaper/releases/latest) and choose a download under **Assets**.

- **Windows 10 or 11 x64** — Run the MSI and open **Atmos** from the Start menu. For a portable copy, extract the entire Windows ZIP and run `Atmos.exe`. The native Windows preview is unsigned.
- **Ubuntu 24.04 amd64** — Download the classic edition’s `.deb` and run `sudo apt install ./atmos-wallpaper_0.4.12-1_amd64.deb` from the download folder. Open **Atmos** from Applications. For live wallpaper playback, sign in to **Ubuntu on Xorg**.

Quit any previous player before switching versions. Both editions require OpenGL 3.3 for the included landscapes. Select a wallpaper and click **Apply wallpaper**.

### Low impact playback

**Settings → Playback → Low impact** is on by default, including after an upgrade. It limits animated wallpapers to 15 FPS on external power and 10 FPS on battery. Atmos renders about two million pixels per animated scene at most and scales the result to your screen. Still wallpapers and PNG exports keep their usual resolution. Turn Low impact off to restore your previous frame limit and rendering resolution.

The desktop player runs at a lower CPU priority. With automatic pausing enabled, a maximized or fullscreen app pauses the animation on the display it covers, even when you work on a different monitor. Windows also suspends playback when the session locks or the display turns off. A manual pause stays in place until you choose Resume.

### Windows desktop protection

When restoring your wallpapers, Atmos waits briefly for Explorer and checks that each wallpaper sits behind the desktop icons, taskbar and ordinary app windows. If that order changes, Atmos withdraws the affected wallpaper and retries automatically. Your assignments and manual pauses stay saved. This protection also works when automatic pausing is off.

### Updates

While the editor is open, Atmos checks this repository’s latest public release on GitHub once a day. You can turn off **Check GitHub daily** in Settings or select **Check for updates** at any time. The request includes the app version. Your media, library and monitor settings stay on your computer.

When a newer version appears, save your edits, open **Settings** and select **Download and install**. Atmos verifies the package size and SHA-256 digest reported by GitHub before handing it to your system installer. Approve the installation prompt to continue.

- On Windows, Atmos closes the editor and tray player for the update. After a successful installation, the new version opens automatically and restores saved wallpapers and manual pauses. If you started from a portable ZIP, the updater opens the installed copy under Program Files and leaves the portable folder untouched.
- On Ubuntu, the updater uses APT and prompts for authorization. Stop playback and reopen the installed app from Applications after updating. Your source checkout stays unchanged.

## Included wallpapers

| Last Train | Ember Cape | Far Side |
| --- | --- | --- |
| ![A mountain station at dusk](assets/wallpapers/platform.jpg) | ![A lighthouse at sunset](assets/wallpapers/beacon.jpg) | ![An astronaut beneath a ringed planet](assets/wallpapers/orbit.jpg) |
| Clouds cross the sunset and fog drifts between the ridges. Branches sway and the lamps reflect in puddles. | Wind moves two cloud layers. Waves break the sun’s reflection into moving bands. | High clouds cross the sky while mist flows through three mountain passes. |

Atmos includes three wallpapers. Each runs its own **Landscape** simulation using OpenGL 3.3. The artwork supplies the fixed landmarks. The renderer computes the moving surfaces, light and atmosphere at playback time. Each simulation follows the contours of its specific illustration.

In the library, open **Effects** on Linux or **Quick controls** in the native Windows app. In Studio, select the landscape layer to adjust speed and individual effects. Switch off rain in **Last Train** to see the reflected lights more clearly. Change the wind to see the leaves respond.

For a standalone preview, run `python3 art/preview_landscapes.py` in this checkout. Open `dist/previews/landscapes.html` in a WebGL 2 browser. It includes the images and shaders and runs offline.

For your own artwork, Studio also offers independent layers such as **Ripples**, **Beacon**, **Aurora** and **Meteors**.

Atmos keeps the original Drift library paths for compatibility.

The [native Windows 0.4.12 preview](native/README.md) includes the Rust player, Studio, CLI and MCP server. See [the quick start](native/START%20HERE.txt) for import, playback and editing. It shares the classic edition’s library and does not execute custom Python layers.

## Classic edition (0.4.12)

Atmos is a local wallpaper editor and player for Windows and Linux. Scenes can contain a live 3D environment, photo, gradient and ordered overlays. One wind field drives procedural clouds, tree movement, particles and flight. A Python layer can run a custom simulation with persistent state.

## Windows x64 preview

Extract the whole ZIP into a folder and launch **Atmos.exe**. The runtime is included. Keep this folder together. To add a launcher, open the settings gear and choose **Create desktop shortcut**. Create the shortcut after choosing a permanent folder.

### Import a prepared wallpaper

Quit the previous version from the tray before upgrading. Check for **Atmos 0.4.12** in Settings. Drop the original GLB file onto **Atmos.exe** or into **Library**, or choose **Import**. Atmos recognizes prepared camera projections and saves them to **My scenes** with their lighting and weather. The preview shows the full composition. Choose **Apply wallpaper** to start playback or **3D effects** to adjust the simulation.

Opening the same unchanged file again selects the existing copy. If you edited it, importing the original creates a separate copy. Untouched projections saved by 0.2.0 with generic sky settings recover their original defaults when opened. Files remain local in `%LOCALAPPDATA%\drift`. Ordinary Blender models still open in Studio.

### Switching docks and monitors

**Apply wallpaper** defaults to the current **Primary monitor**. Choose **Identify displays** to label your screens, then select a specific monitor to give it a separate wallpaper. Atmos remembers each scene, manual pause and framing when you reconnect. Changing the primary display does not move a saved wallpaper. If a dock hides the monitor serial, changing ports can require a new assignment. See [Monitor identity](native/README.md#monitor-identity) for details.

**All monitors** replaces individual choices and covers future connections. If you used it before, select **Settings → Desktop → Use saved monitors only** to keep your current and saved screens and leave new monitors alone.

Closing the editor leaves playback running in the Windows notification area. **Quit Atmos** keeps assignments for the next launch. **Stop** clears the selected assignment. Enable **Settings → Start Atmos with Windows** to restore wallpapers at sign-in.

 Windows playback targets Explorer on Windows 10 and 11. This unsigned preview was tested under Wine with two simulated Explorer window arrangements. A native Windows desktop test is still pending.

The command line interface is **atmos-cli.exe**. These examples run from PowerShell in the extracted folder.

```powershell
.\atmos-cli.exe list
.\atmos-cli.exe render last-train "$env:TEMP\last-train.png" --time 6
.\atmos-cli.exe status
```

## Creating a 3D scene

Import a Blender model to control rain, water, wind, lights, clouds and fireflies independently. Atmos computes each effect during playback.

1. Build the environment in Blender. Keep parts that need independent behaviors as separate objects. Place a perspective camera and, optionally, point lights.
2. Use **File → Export → glTF 2.0** and choose **glTF Binary (.glb)**. Include cameras, lights and any object animation you want. Disable compression. Bake complex materials to a base-color image before exporting. Keep your original Blender project.
3. In Atmos choose **Import**, select the GLB, then open **Object motion** on the 3D environment layer. Pick a mesh and a behavior. For example, apply **Wind bending** to a tree or **Reflecting water** to a horizontal lake with its origin at the water level. Use **Freeze animation** to hold a single object's original transform. Choose **Update object**.
4. Set the camera and sun angle, wind direction, gusts and individual simulation switches. **Save & apply** sends the finished scene to the selected monitor. Switch effects from the Library or use **Customize** to keep editing.

The renderer needs OpenGL 3.3 or newer. It supports rigid triangle meshes, base colors, embedded JPEG or PNG base-color textures, vertex colors, basic emission and roughness, a perspective camera, up to eight point lights, and object translation, rotation and scale keyframes. One horizontal reflection plane is shared by the water meshes. Curved animation tracks use their sampled key values. The camera switch can frame the model automatically. General 3D rendering scales to a maximum of 1920 pixels on the long side. Fixed-camera projections use up to 2560 pixels. Two-dimensional overlays are composited at the scene resolution.

### Fixed-camera simulations

Some Blender projects combine a photograph with depth geometry. Atmos recognizes a prepared GLB with a version 2, 3 or 4 `driftProjection` rig. Its camera, collision volumes, water surfaces, branch weights and lamp positions drive a fixed 60 Hz simulation. Ordinary GLBs use the object controls described above. The Windows ZIP includes the simulation library. Running this rig from a Linux source checkout also needs a C compiler and a writable `dist/` directory on the first run.

**3D effects** switches the rain, clouds, tree movement, pavement ripples, mist, headlights, streetlights, city windows, moths and exhaust. The effect names for a given file are listed by `atmos-cli.exe objects ID`. In **Customize**, density controls rainfall, humidity controls cloud formation, and idle sets the rate of exhaust pulses. Headlight power and streetlight power are independent. Use the weather controls to change the wind and gust strength. Rain can stop while the pavement stays wet. The original car, buildings and reflections come from the photograph.

Version 4 supports Cycles lighting passes for a fixed camera. It combines the rendered background, vegetation and reflections with independent headlight and streetlight passes. Each lighting texture contains scattered light above the direct light received by the ground. The player uses a separate transmission mask to dim the background through the mist. Cloud volume, wind, rain impacts, exhaust and light levels evolve during playback. Use **Library → Import** with a prepared GLB to retain the embedded wind, gust and seed settings. Earlier builds cannot open this version.

Each running display keeps its own state. Previewing a distant time directly uses a short warm-up, so a seek beyond 30 seconds can differ from uninterrupted playback. Short previews with the same seed and settings are reproducible. No separate video, Blender installation or user Python approval is required.

Use a self-contained GLB up to 128 MiB with at most two million triangles. Skeletal animation, morph targets, Blender physics caches, arbitrary shader nodes, compressed geometry and native .blend loading are outside this preview. Bake or simplify those elements before export. Only import models you trust.

## Linux source checkout

Run `./atmos` from this checkout. Run `./install-launcher` once to add **Atmos** to the Ubuntu applications menu. The launcher points at this directory. Run the installer again if you move the checkout.

The tested target is Ubuntu 24.04, GNOME on X11, Python 3.12. For a fresh system install these distribution packages.

```sh
sudo apt install python3-gi python3-gi-cairo python3-cairo python3-pil python3-numpy python3-jsonschema gir1.2-gtk-3.0 gir1.2-wnck-3.0 librsvg2-common bubblewrap
```

## Using Atmos

- **Library** previews a scene. Drag the divider to resize the gallery. Select **Effects** or **3D effects** below the full preview to switch effects on or off. Changes save automatically. Editing a built-in this way creates a personal copy.
- **Import** accepts a Blender GLB, JPEG, PNG, WebP, scene JSON or Python scene. **New scene** starts with a gradient.
- **Studio** lets you order layers, set visibility, position effects by clicking the preview, adjust colors, edit Python, and change wind, gusts and seed. The top layer in the list draws last. To mask a foreground object, add a Cutout above the effects to hide, trace the outline and click Finish outline.
- **Save** keeps an editable scene. Editing a starter saves a new copy. **Save & apply** runs it on the desktop. Eye switches on an applied custom scene save visibility immediately. Other edits take effect on the desktop when saved.
- The monitor icon during playback or the settings gear lets you pause, stop, set a frame cap, and automatically pause each screen covered by a maximized or fullscreen window. Close the editor to release its resources. The player runs separately until stopped or logged out. Stopping reveals the original wallpaper.
- **Agent tools** shows editable scene JSON, a copyable prompt and a local MCP configuration. See [the agent guide](AGENTS.md) for commands and recipes.

The wind graph shows 24 seconds of the scene’s wind, including gusts. The apricot marker follows the preview clock. Change Wind, Gusts or Seed in Studio to see how the pattern changes.

Shortcuts include Ctrl+F for search, Ctrl+N for a new scene, Ctrl+S to save in Studio, and F11 for full screen. Escape closes full screen.

## How it works

The GTK editor, desktop players and command line tools share a Cairo compositor and an offscreen OpenGL renderer for 3D layers. Library tiles are stills. The player caches static backgrounds, skips animation ticks for still scenes, and limits the update rate for clouds. Frame cost varies with resolution, scene complexity and hardware. No benchmark against Wallpaper Engine has been performed.

On Windows, the player uses a separate child window and simulation clock behind Explorer’s desktop icons on each assigned monitor. On Linux, all screens share the same scene. When no compatible wallpaper surface is available, Atmos reports an error and leaves the desktop alone. The X11 player uses one click-through desktop window per monitor. Neither player replaces the system wallpaper setting. Wayland desktop playback, video playback, audio and startup at login are outside this version.

Custom JSON and managed images live under `%LOCALAPPDATA%\drift` on Windows and `$XDG_DATA_HOME/drift`, normally `~/.local/share/drift`, on Linux. Set `ATMOS_HOME` to isolate another library. Back up the scenes, images and models directories. Moving JSON to a second library also requires copying its image and GLB files. A change to a source image or Python file after import does not modify a saved scene.

If you saved a copy of a wallpaper that an earlier version included, keep its original artwork when upgrading. Copy the referenced JPEG from the old installation’s `assets/wallpapers` into your library’s `images` folder, or the GLB from `assets/models` into `models`. Keep the original filename and reopen Atmos.

## Custom code

On Windows, **Python programs run with your Windows account permissions**, including access to files and the network. The separate worker keeps the editor responsive. Only the bundled Koi Pond source is pre-approved. For other programs, review the source in **Studio → Edit Python → Update preview** and approve it only if you trust it. Editing the code requires new approval. Delete the relevant approval files or the entire `trusted` directory in your library to revoke approvals for future launches. Ordinary effects such as clouds and rain need no code approval.

On Linux, a program layer runs in a separate bubblewrap worker with a private network namespace, read-only access to system libraries and fonts, a frame buffer, and time and memory limits. An unsupported worker setup fails closed.

## Development

To build the Ubuntu package from a Git checkout, install `build-essential` and `desktop-file-utils`, then run `./packaging/build_deb.sh`. The package in `dist/` includes both compiled simulation libraries. For the Windows installer and ZIP, see the [native build instructions](native/README.md#build-and-verify).

For in-app updates, keep the version in `atmos_app/__init__.py`, `native/Cargo.toml` and the Windows manifest in sync. Publish a full GitHub release tagged `vX.Y.Z` with `Atmos-X.Y.Z-windows-x64.msi` and `atmos-wallpaper_X.Y.Z-1_amd64.deb` attached. The updater ignores draft releases and prereleases.

```sh
/usr/bin/python3 -m unittest discover -s tests -v
./atmos render last-train /tmp/last-train.png --time 6
./atmos render examples/koi-pond.py /tmp/koi.png --time 4
```

The desktop tests start a private Xvfb display if the `xvfb` package is present. Other tests run headlessly. The app uses [Inter](assets/fonts/OFL.txt) and [Lucide icons](assets/icons/LICENSE). [Bundled artwork and prompts](assets/wallpapers/ART.md) are included. User media stays in the local library.


## Building the Windows ZIP from source

On Ubuntu, use Python 3, Zig, ImageMagick, curl, GNU tar, zstd and glib-compile-schemas. Set `ZIG` to the path to the Zig executable if it is outside PATH. Run `python3 packaging/build_windows.py` from the repository root. The script verifies pinned MSYS2 runtime packages, builds the launchers and rendering DLLs, and writes a portable ZIP under `dist/`. It excludes personal libraries. Use a fresh extraction for testing and distribution.

To smoke-test the extracted build under Wine, set a private WINEPREFIX on a disposable Xvfb display and run `python3 tests/windows_release.py "/path/to/Atmos"` with Pillow installed. Use two extended displays in the test server to cover per-monitor behavior. This checks scene rendering, MCP output, imports, code approval and playback under two simulated desktop window layouts. Verify icon clicks and playback on native Windows before marking a release stable.
