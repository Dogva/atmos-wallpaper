# Creating wallpapers with Atmos

Atmos runs local scenes. Use the executable next to this guide. The GUI, CLI and MCP tools use the same scene model, renderer and local library. There is no model key to configure.

## Windows

Use `.\atmos-cli.exe` in PowerShell in place of `./atmos` in every example. Replace Linux paths with Windows paths, for example `"$env:TEMP\preview.png"`. Use UTF-8 for scene files. The editor is `Atmos.exe`. **Agent tools → Copy MCP configuration** gives the absolute path to the CLI.

When targeting a single screen, call `.\atmos-cli.exe status` to find its number and use `.\atmos-cli.exe apply windward --monitor 2`. Pause, resume and stop accept the same option. Omitting it targets all screens. Read the `monitors` array to see every assignment. The top-level scene ID is null for mixed scenes.

## Working with Blender

Export an uncompressed self-contained glTF Binary file with a perspective camera. Use `./atmos model scene.glb > scene.json` to import it. Use `./atmos objects scene.json` to inspect node numbers and default behaviors. The `world` layer references the managed GLB. Set its `objects` map using string node numbers, for example `{"3":"wind","4":"water","7":"freeze"}`. Use the actual numbers returned for the imported model. Each scene supports one world layer. Put overlays above it.

Name a mesh `Wind_Cedar`, `Water_Lake`, `Light_Window`, `Float_Boat` or `Spin_Rotor` in Blender to set its default behavior. Use separate meshes for independently controlled effects. Water should be horizontal with its origin at the surface. Spin uses the local Y axis of the exported model. Static uses the original mesh and its enabled animation tracks. Freeze holds the original local pose. Hidden hides the whole subtree. See the Windows guide in README.md for supported features.

Use `./atmos show lantern-lake` and `./atmos objects lantern-lake` for examples. The world switches are `wind`, `water`, `float`, `spin`, `lights`, `animation`, `clouds`, `fog`, `rain`, `fireflies` and `drift`. Toggle just the 3D rain with `./atmos toggle ID world.rain off`. An unqualified rain toggle also changes matching foreground layers. Render several frames before saving, and preview the scene with each requested simulation switched off.

## Quick start

1. Run `./atmos list` and `./atmos show windward` to see an example. Use a new file or stdin for a draft. The CLI prints JSON.
2. For a user photo run `./atmos photo /absolute/path/photo.jpg > /tmp/scene.json`. This copies the photo and writes a minimal scene pointing to the managed image. The source stays intact. For a new illustration, use a solid or gradient background or import your artwork.
3. Run `./atmos render /tmp/scene.json /tmp/grid.png --grid`. Inspect the image. The origin is top left. A point at half width and three quarters height is `[0.5, 0.75]`. Use a point on the photo for each localized effect.
4. Add layers in the JSON. Run `./atmos validate /tmp/scene.json`. Use `./atmos schema` for all fields and bounds.
5. Compare frames at different times, for example `./atmos render /tmp/scene.json /tmp/preview.png --time 2` and another at 8 seconds. Check alignment, atmosphere, readability and occlusion. Test with weather layers hidden as well.
6. Run `./atmos save /tmp/scene.json` to add a new scene. Use `--replace ID` only when updating an existing custom scene. Return the ID to the user. When the user wants it on the desktop, run `./atmos apply ID`.

An open Library refreshes when it receives focus. Playback controls are `status`, `pause`, `resume` and `stop`. Stop reveals the previous desktop. Use `./atmos toggle ID rain off` or `./atmos toggle ID clouds on` to change a saved effect. A label or zero-based index targets one layer. A type affects all matching layers. Toggling a starter creates a new copy and returns its ID. Toggling a running scene also updates playback.

## Illustrated landscapes

`./atmos show ember-cape`, `./atmos show last-train` and `./atmos show far-side` have a single `landscape` layer. It uses the matching bundled artwork. Keep one landscape per scene, with optional overlays above it. The supported switches depend on the image.

- `beacon.jpg` supports `water` and `clouds`.
- `platform.jpg` supports `clouds`, `mist`, `lights`, `foliage`, `puddles` and `rain`.
- `orbit.jpg` supports `clouds` and `mist`.

Use `./atmos toggle ID landscape.water off` to target the landscape alone. Each switch defaults to on. Setting `speed` to zero holds a still frame. Use the scene weather to adjust wind, gusts and seed. To check a draft, render at 2 and 8 seconds and test individual switches.

## Local MCP

Use **Agent tools → Copy MCP configuration** for the actual absolute path. The server runs as `/absolute/path/to/atmos mcp` over stdio. It exposes these ten tools.

| Tool | Use |
| --- | --- |
| `library` | Get IDs, image keys and player status |
| `read_scene` | Read an existing scene by `id` |
| `scene_fields` | Get scene keys and examples. Pass `layer` for its specific bounds and defaults |
| `import_model` | Import an uncompressed Blender GLB by local `path` and get a scene and object list |
| `model_objects` | Pass a managed `model` key to see node indices and behaviors |
| `import_photo` | Pass a user-supplied local `path` to obtain an editable scene |
| `preview` | Pass `scene` as an ID or full object, optional `time` and `grid`. Returns a PNG directly |
| `save_scene` | Pass a `scene` object and optional `replace` ID |
| `toggle_layer` | Pass `id`, `layer` and boolean `visible` |
| `playback` | Pass `action` and an `id` for apply. On Windows include an optional `monitor` number |

## A car photo on a rainy night

Start with a clear version of the image. A visibility switch can only remove effects added as layers. For a video, use a clean frame and remove any baked-in weather with an image editor if needed. Preserve the user's original media.

Here is one possible layer list. Replace the example coordinates with measurements from the grid. Keep each independent effect in its own layer and use descriptive labels.

```json
[
  {"type":"clouds","label":"Storm clouds","height":0.46,"coverage":0.68,"shadow":"#081124","color":"#405574","speed":0.6,"opacity":0.78},
  {"type":"cutout","label":"Foreground skyline","points":[[0,0.36],[0.28,0.3],[0.55,0.4],[1,0.34],[1,1],[0,1]]},
  {"type":"glow","label":"Left headlight","x":0.5,"y":0.7,"size":0.06,"color":"#ffd49c","opacity":0.42},
  {"type":"fireflies","label":"Moths by the lamp","x":0.45,"y":0.2,"count":20,"width":0.06,"height":0.08,"size":0.7},
  {"type":"rain","label":"Rain and pavement splashes","count":500,"ground":0.65,"splashes":true,"size":0.8,"opacity":0.45}
]
```

Layers paint back to front. A cutout restores pixels from the clear background in a polygon. Place it above the weather that goes behind the car, then add highlights and foreground weather. An `image` layer can also hold a transparent PNG from `./atmos import-image`. Set scene `aspect` to 1.77777778 to keep a 16 by 9 composition aligned across displays. `focus` between 0 and 1 controls the vertical crop in Library thumbnails. The main preview shows the full composition. `weather` can contain `wind` from -1 to 1, `gusts` from 0 to 1, and integer `seed` from 1 to 99999. The [Windward scene](examples/windward.json) shows how to combine simulated layers.

## Custom simulation code

Use [Koi Pond](examples/koi-pond.py) as a working reference. Test a script directly with `./atmos render my-scene.py /tmp/test.png --time 4`, then `./atmos save my-scene.py`. In a photo scene add a single `program` layer and put the Python source in its `code` field. Studio can edit it. It can run between other layers.

The script executes once per renderer. Keep positions, velocities and timers in module globals. Define `update(dt, wind)` for fixed simulation steps of 1/60 second and `draw(ctx)` for a transparent Pycairo frame. The environment supplies pixel dimensions `W` and `H`, seeded `rng`, `cairo` and the clean background as the Cairo image surface `photo`. Wind is signed. Use elapsed time and seeded randomness for new events. Globals persist during uninterrupted playback. Loading a different scene or rebuilding a preview reinitializes the script.

For responsiveness the worker limits initial simulation catch-up to 10 seconds and later catch-up to half a second per frame. Compare scripted previews within the first 10 seconds. Playback continues indefinitely. Use standard Python math and bundled Cairo access. Linux runs code in a restricted worker without network or user file access. Windows runs approved Python with your account permissions, including file and network access. Only the bundled Koi Pond code is pre-approved. On Windows, save your draft and ask the user to review a custom program in Studio → Edit Python → Update preview before rendering or running it. Approval is tied to the exact source. Never add or modify approval records on the user's behalf. Do not embed secrets in scene files.
