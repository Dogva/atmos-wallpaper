use crate::{context, library::*, model::Model, player::control, renderer::Renderer};
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value as V};
use std::{
    io::{self, BufRead, Cursor, Write},
    path::Path,
    time::Instant,
};
pub fn source(id: &str) -> Result<V> {
    if id == "-" {
        let s = serde_json::from_reader(io::stdin())?;
        validate(&s)?;
        Ok(s)
    } else if id.contains('.') {
        import(Path::new(id))
    } else {
        read(id)
    }
}
pub fn listing() -> V {
    V::Array(list().iter().map(|(k,v)|json!({"id":k,"name":v["name"],"motion":if moving(v){"animated"}else if clock_visible(v){"clock"}else{"still"}})).collect())
}
fn images() -> V {
    let mut keys: Vec<_> = START
        .as_object()
        .unwrap()
        .values()
        .filter_map(|scene| scene["background"]["image"].as_str())
        .map(str::to_owned)
        .collect();
    if let Ok(files) = home().join("images").read_dir() {
        for f in files.flatten() {
            if f.path().extension().is_some_and(|e| e == "png") {
                keys.push(f.file_name().to_string_lossy().into_owned());
            }
        }
    }
    keys.sort();
    keys.dedup();
    json!(keys)
}
fn objects(key: &str) -> Result<V> {
    Ok(Model::load(&bytes(&asset(key)?)?, None)?.objects())
}
pub fn save_live(s: &V, replace: Option<&str>) -> Result<String> {
    let id = save(s, replace)?;
    if replace.is_some() {
        control("refresh", &id, None)?;
    }
    Ok(id)
}
pub fn toggle(id: &str, name: &str, visible: bool) -> Result<V> {
    let mut s = read(id)?;
    let mut updated = 0;
    for (i, l) in s["layers"].as_array_mut().unwrap().iter_mut().enumerate() {
        let field = name.strip_prefix("world.").unwrap_or(name);
        let effect = name.strip_prefix("landscape.").unwrap_or(name);
        if l["type"] == "landscape" && landscape_effects(l).contains(&effect) {
            l[effect] = json!(visible);
            updated += 1
        } else if l["type"] == "world" && (WORLD.contains(&field) || EFFECTS.contains(&field)) {
            l[field] = json!(visible);
            updated += 1
        } else if l["type"] == name || l["label"] == name || i.to_string() == name {
            l["visible"] = json!(visible);
            updated += 1
        }
    }
    ensure!(updated > 0, "No matching layer");
    let key = save_live(&s, START.get(id).is_none().then_some(id))?;
    Ok(json!({"id":key,"updated":updated}))
}
pub fn render(scene: &V, w: i32, h: i32, t: f64, grid: bool) -> Result<Vec<u8>> {
    ensure!(
        w > 0 && h > 0 && w <= 8192 && h <= 8192 && w * h <= 34_000_000,
        "Choose a smaller render"
    );
    let framing = crate::framing::Framing::default();
    let mut r = Renderer::for_display(scene, framing, (w, h), false)?;
    let target = r.frame(scene, t)?;
    let (rw, rh) = (target.w, target.h);
    let src = image::RgbaImage::from_raw(rw as _, rh as _, target.read()).unwrap();
    let mut img = framing.placement((rw, rh), (w, h)).compose(src, (w, h));
    if grid {
        for (x, y, px) in img.enumerate_pixels_mut() {
            if (10 * x) % (w as u32) < 10 || (10 * y) % (h as u32) < 10 {
                *px = image::Rgba([49, 240, 207, 255])
            }
        }
    }
    let mut stream = Cursor::new(vec![]);
    img.write_to(&mut stream, image::ImageFormat::Png)?;
    Ok(stream.into_inner())
}
pub fn cli(a: &[String]) -> Result<()> {
    let arg = |i: usize| a.get(i).map(String::as_str).context("Missing argument");
    let opt = |k: &str| a.windows(2).find(|p| p[0] == k).map(|p| p[1].as_str());
    let flag = |k: &str| a.iter().any(|x| x == k);
    let cmd = arg(0).unwrap_or("help");
    let r = match cmd {
        "list" => listing(),
        "images" => images(),
        "show" => read(arg(1)?)?,
        "schema" => SCHEMA.clone(),
        "model" | "photo" => import(Path::new(arg(1)?))?,
        "import-image" => json!({"image":import(Path::new(arg(1)?))?["background"]["image"]}),
        "import" => json!({"id":library_import(Path::new(arg(1)?))?}),
        "save" => json!({"id":save_live(&source(arg(1)?)?,opt("--replace"))?}),
        "validate" => json!({"valid":true,"name":source(arg(1)?)?["name"]}),
        "objects" => {
            let s = source(arg(1)?)?;
            if let Some(l) = world(&s) {
                json!([objects(l["model"].as_str().unwrap())?])
            } else {
                json!([])
            }
        }
        "toggle" => toggle(
            arg(1)?,
            arg(2)?,
            match arg(3)? {
                "on" => true,
                "off" => false,
                _ => bail!("Expected on or off"),
            },
        )?,
        "apply" | "pause" | "resume" | "status" | "stop" => control(
            cmd,
            if cmd == "apply" { arg(1)? } else { "" },
            opt("--monitor").map(str::parse).transpose()?,
        )?,
        "render" | "benchmark" => {
            let s = source(arg(1)?)?;
            let w = opt("--width").unwrap_or("1920").parse()?;
            let h = opt("--height").unwrap_or("1080").parse()?;
            let t = opt("--time").unwrap_or("0").parse()?;
            context::init()?;
            if cmd == "render" {
                let path = arg(2)?;
                std::fs::write(path, render(&s, w, h, t, flag("--grid"))?)?;
                json!({"file":path})
            } else {
                let fps = opt("--fps").unwrap_or("60").parse::<u32>()?;
                ensure!(
                    (1..=60).contains(&fps),
                    "Choose a rate between 1 and 60 fps"
                );
                let frames = opt("--frames")
                    .unwrap_or("120")
                    .parse::<usize>()?
                    .clamp(1, 3600);
                let mut r = Renderer::new(&s, w, h)?;
                let readback = flag("--readback");
                for i in 0..8 {
                    r.frame(&s, t + i as f64 / fps as f64)?;
                }
                unsafe { gl::Finish() }
                let now = Instant::now();
                for i in 8..frames + 8 {
                    let out = r.frame(&s, t + i as f64 / fps as f64)?;
                    if readback {
                        std::hint::black_box(out.read());
                    }
                }
                unsafe {
                    gl::Finish();
                    ensure!(gl::GetError() == 0, "GL error during benchmark")
                }
                json!({
                    "frames":frames, "simulation_fps":fps, "budget_ms":1000. / fps as f64,
                    "ms_per_frame":now.elapsed().as_secs_f64()*1000./frames as f64,
                    "readback":readback
                })
            }
        }
        "mcp" => return mcp(),
        "help" | "--help" => {
            json!({"commands":"list, show, images, import, photo, model, objects, import-image, schema, validate, save, render, toggle, apply, status, pause, resume, stop, benchmark, mcp"})
        }
        _ => bail!("Unknown command {cmd}"),
    };
    println!("{}", serde_json::to_string_pretty(&r)?);
    Ok(())
}
fn call(name: &str, a: &V, ready: &mut bool) -> Result<V> {
    let strarg = |k: &str| a[k].as_str().with_context(|| format!("Missing {k}"));
    let v = match name {
        "library" => {
            json!({"wallpapers":listing(),"images":images(),"desktop":control("status","",None)?})
        }
        "read_scene" => read(strarg("id")?)?,
        "scene_fields" => {
            if let Some(layer) = a["layer"].as_str() {
                fields(layer).context("Unknown layer")?.clone()
            } else {
                SCHEMA.clone()
            }
        }
        "import_photo" => import(Path::new(strarg("path")?))?,
        "import_model" => {
            let s = import(Path::new(strarg("path")?))?;
            json!({"objects":objects(s["layers"][0]["model"].as_str().context("Expected a GLB")?)?,"scene":s})
        }
        "model_objects" => objects(strarg("model")?)?,
        "preview" => {
            use base64::Engine;
            let s = if let Some(id) = a["scene"].as_str() {
                read(id)?
            } else {
                a["scene"].clone()
            };
            if !*ready {
                context::init()?;
                *ready = true;
            }
            let png = render(
                &s,
                960,
                540,
                a["time"].as_f64().unwrap_or(0.),
                a["grid"] == true,
            )?;
            return Ok(
                json!({"content":[{"type":"image","mimeType":"image/png","data":base64::engine::general_purpose::STANDARD.encode(png)}]}),
            );
        }
        "save_scene" => json!({"id":save_live(&a["scene"],a["replace"].as_str())?}),
        "toggle_layer" => toggle(
            strarg("id")?,
            strarg("layer")?,
            a["visible"].as_bool().context("Expected visible switch")?,
        )?,
        "playback" => {
            let action = strarg("action")?;
            ensure!(
                matches!(action, "apply" | "status" | "stop" | "pause" | "resume"),
                "Invalid command"
            );
            let monitor = a["monitor"].as_i64().map(i32::try_from).transpose()?;
            control(
                action,
                if action == "apply" { strarg("id")? } else { "" },
                monitor,
            )?
        }
        _ => bail!("Unknown tool"),
    };
    Ok(json!({"content":[{"type":"text","text":v.to_string()}]}))
}
pub fn fields(kind: &str) -> Option<&'static V> {
    SCHEMA["properties"]["layers"]["items"]["oneOf"]
        .as_array()?
        .iter()
        .find(|s| s["properties"]["type"]["const"] == kind)
        .map(|s| &s["properties"])
}
fn mcp() -> Result<()> {
    let tools: V = serde_json::from_str(include_str!("../tools.json"))?;
    let mut ready = false;
    for line in io::stdin().lock().lines() {
        let Ok(req) = serde_json::from_str::<V>(&line?) else {
            println!(
                "{}",
                json!({"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Invalid JSON"}})
            );
            continue;
        };
        let Some(id) = req.get("id") else { continue };
        let p = &req["params"];
        let mut reply = json!({"jsonrpc":"2.0","id":id});
        let r = match req["method"].as_str() {
            Some("initialize") => {
                json!({"protocolVersion":p["protocolVersion"].as_str().unwrap_or("2025-06-18"),"capabilities":{"tools":{}},"serverInfo":{"name":"atmos","version":env!("CARGO_PKG_VERSION")}})
            }
            Some("tools/list") => json!({"tools":tools}),
            Some("ping") => json!({}),
            Some("tools/call") => call(
                p["name"].as_str().unwrap_or(""),
                &p["arguments"],
                &mut ready,
            )
            .unwrap_or_else(
                |e| json!({"content":[{"type":"text","text":format!("{e:#}")}],"isError":true}),
            ),
            _ => {
                reply["error"] = json!({"code":-32601,"message":"Unknown method"});
                V::Null
            }
        };
        if !r.is_null() {
            reply["result"] = r
        }
        println!("{reply}");
        io::stdout().flush()?;
    }
    Ok(())
}
