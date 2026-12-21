# Atmos native preview

Use atmos-cli.exe in the extracted Windows folder. Keep private media local.
The editor, commands and MCP server share %LOCALAPPDATA%\drift. Do not run
custom Python in this build. Saved scenes with the original Koi Pond script use a native effect.

1. Use `atmos-cli.exe list` and `atmos-cli.exe show last-train` to inspect the library.
2. Use `model "scene.glb"` or `photo "image.jpg"` to create a draft. Use `import "scene.glb"` to save a ready wallpaper. Keep the original and its weather defaults.
3. Use `schema` for parameter bounds and `objects ID` to inspect Blender nodes. Map string node indices to static, wind, water, light, float, spin, freeze or hidden in the world layer's objects field. Fixed projections use their own simulation controls.
4. Use `validate draft.json`, then `render draft.json preview.png --grid --time 2` and another frame at 8 seconds. Coordinates are normalized from the top left. Add layers back to front and compare with the simulation switched off.
5. Use `save draft.json` to create a scene. Use `--replace ID` only to update a custom scene deliberately. Use `toggle ID world.rain off` or `toggle ID world.clouds on` for individual effects.
6. Use `status` for display numbers. Only when requested, use `apply ID --monitor 2`. Pause, resume and stop accept the same monitor option. Omitting it targets all displays. Each monitor reports fit and zoom. Fit at 100% shows the full scene. Change framing per display in Settings. On 16:10 displays, supported projection scenes render more sky above the image. Use render with --width 1920 --height 1200 to check placement.

For illustrated landscapes, open **Quick controls** or use `atmos-cli.exe toggle ID landscape.clouds off`. Ember Cape supports water and clouds. Last Train supports clouds, mist, lights, foliage, puddles and rain. Far Side supports clouds and mist.

Settings in Atmos.exe copies the stdio MCP configuration. The command is
`atmos-cli.exe mcp`. Tools include library, read_scene, scene_fields, import_model,
model_objects, import_photo, preview, save_scene, toggle_layer and playback.
