use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value as V};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{Cursor, Write},
    path::{Path, PathBuf},
    sync::LazyLock,
};
pub static SCHEMA: LazyLock<V> =
    LazyLock::new(|| serde_json::from_str(include_str!("../schema.json")).unwrap());
pub static START: LazyLock<V> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../assets/scenes.json")).unwrap());
pub const EFFECTS: [&str; 10] = [
    "rain",
    "clouds",
    "wind",
    "water",
    "streetlights",
    "lights",
    "fog",
    "exhaust",
    "fireflies",
    "twinkle",
];
pub const WORLD: [&str; 11] = [
    "rain",
    "clouds",
    "wind",
    "water",
    "lights",
    "fog",
    "fireflies",
    "drift",
    "float",
    "spin",
    "animation",
];
pub fn landscape_effects(layer: &V) -> &'static [&'static str] {
    match layer["image"].as_str() {
        Some("beacon.jpg") => &["water", "clouds"],
        Some("platform.jpg") => &["clouds", "mist", "lights", "foliage", "puddles", "rain"],
        Some("orbit.jpg") => &["clouds", "mist"],
        _ => &[],
    }
}
pub fn on(l: &V, k: &str) -> bool {
    l[k].as_bool().unwrap_or_else(|| {
        l["type"] == "landscape" || !matches!(k, "rain" | "fireflies" | "drift" | "low_impact")
    })
}
#[cfg(any(windows, test))]
pub fn frame_limit(prefs: &V, battery: bool) -> u64 {
    let requested = prefs["fps"].as_u64().unwrap_or(60).clamp(1, 60);
    if on(prefs, "low_impact") {
        requested.min(if battery { 10 } else { 15 })
    } else {
        requested
    }
}
pub fn n(v: &V, k: &str, d: f32) -> f32 {
    v[k].as_f64().map_or(d, |x| x as f32)
}
pub fn layers(s: &V) -> &[V] {
    s["layers"].as_array().map_or(&[], |a| a)
}
pub fn world(s: &V) -> Option<&V> {
    layers(s).iter().find(|l| l["type"] == "world")
}
// Match the compositor. Animation underneath an opaque world cannot affect
// any pixel, even when an overlay cuts back to the original background.
fn exposed_layers(s: &V) -> &[V] {
    let stack = layers(s);
    let start = stack
        .iter()
        .position(|l| l["type"] == "world" && on(l, "visible") && n(l, "opacity", 1.) >= 1.)
        .unwrap_or(0);
    &stack[start..]
}
pub fn clock_visible(s: &V) -> bool {
    exposed_layers(s)
        .iter()
        .any(|l| l["type"] == "clock" && on(l, "visible") && n(l, "opacity", 1.) > 0.)
}
#[cfg(any(windows, test))]
pub fn until_next_minute() -> std::time::Duration {
    let ms = chrono::Utc::now().timestamp_millis().rem_euclid(60000);
    std::time::Duration::from_millis((60001 - ms) as u64)
}
pub fn moving(s: &V) -> bool {
    exposed_layers(s).iter().any(|l| {
        on(l, "visible")
            && n(l, "opacity", 1.) > 0.
            && n(l, "speed", 1.) > 0.
            && match l["type"].as_str().unwrap_or("") {
                "world" => {
                    if matches!(
                        l["label"].as_str(),
                        Some("Live simulation" | "Projected scene")
                    ) {
                        EFFECTS.iter().any(|k| on(l, k))
                    } else {
                        WORLD.iter().any(|k| on(l, k))
                    }
                }
                "landscape" => landscape_effects(l).iter().any(|k| on(l, k)),
                "orb" | "tint" | "image" | "cutout" | "text" | "hills" | "clock" => false,
                _ => n(l, "speed", 1.) > 0.,
            }
    })
}
pub fn home() -> PathBuf {
    std::env::var_os("ATMOS_HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            let root = std::env::var_os("LOCALAPPDATA")
                .or_else(|| std::env::var_os("XDG_DATA_HOME"))
                .map(PathBuf::from)
                .unwrap_or_else(|| {
                    PathBuf::from(std::env::var_os("HOME").unwrap_or_default()).join(".local/share")
                });
            root.join("drift")
        })
}
fn safe(key: &str) -> bool {
    !key.is_empty()
        && key.len() <= 96
        && key
            .bytes()
            .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-')
}
pub fn asset(key: &str) -> Result<PathBuf> {
    let (name, ext) = key.rsplit_once('.').context("Expected an asset key")?;
    ensure!(
        safe(name) && matches!(ext, "glb" | "png" | "jpg"),
        "Invalid asset key"
    );
    let model = ext == "glb";
    let relative = Path::new("assets")
        .join(if model { "models" } else { "wallpapers" })
        .join(key);
    let file = std::env::current_exe()?.parent().unwrap().join(&relative);
    if file.is_file() {
        return Ok(file);
    }
    #[cfg(not(windows))]
    {
        let src = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join(&relative);
        if src.is_file() {
            return Ok(src);
        }
    }
    let p = home()
        .join(if model { "models" } else { "images" })
        .join(key);
    ensure!(
        p.is_file(),
        "Missing asset {key}. Import the original file."
    );
    Ok(p)
}
pub fn bytes(p: &Path) -> Result<Vec<u8>> {
    ensure!(fs::metadata(p)?.len() <= 128 << 20, "File exceeds 128 MiB");
    Ok(fs::read(p)?)
}
pub fn decode(data: &[u8]) -> Result<image::RgbaImage> {
    let mut r = image::ImageReader::new(Cursor::new(data)).with_guessed_format()?;
    let (w, h) = image::ImageReader::new(Cursor::new(data))
        .with_guessed_format()?
        .into_dimensions()?;
    ensure!(
        w as u64 * h as u64 <= 16_777_216 && w.max(h) <= 16384,
        "Use images up to 16 megapixels"
    );
    let mut limits = image::Limits::default();
    limits.max_alloc = Some(192 << 20);
    r.limits(limits);
    Ok(r.decode()?.into_rgba8())
}
pub fn write(p: &Path, data: &[u8]) -> Result<()> {
    let dir = p.parent().context("Invalid output")?;
    fs::create_dir_all(dir)?;
    let mut tmp = tempfile::NamedTempFile::new_in(dir)?;
    tmp.write_all(data)?;
    tmp.persist(p)?;
    Ok(())
}
pub fn store(data: &[u8], model: bool) -> Result<String> {
    let key = format!(
        "{:x}.{}",
        Sha256::digest(data),
        if model { "glb" } else { "png" }
    );
    let p = home()
        .join(if model { "models" } else { "images" })
        .join(&key);
    if !p.exists() {
        write(&p, data)?
    }
    Ok(key)
}
pub fn import(p: &Path) -> Result<V> {
    let data = bytes(p)?;
    let name = p
        .file_stem()
        .unwrap_or_default()
        .to_string_lossy()
        .chars()
        .take(72)
        .collect::<String>();
    let ext = p
        .extension()
        .unwrap_or_default()
        .to_string_lossy()
        .to_lowercase();
    let s = match ext.as_str() {
        "glb" => {
            let m = crate::model::Model::load(&data, None)?;
            let key = store(&data, true)?;
            m.scene(&name, &key)
        }
        "png" | "jpg" | "jpeg" | "webp" => {
            let im = decode(&data)?;
            let mut b = Cursor::new(Vec::new());
            im.write_to(&mut b, image::ImageFormat::Png)?;
            let aspect = (im.width() as f64 / im.height() as f64).clamp(0.3, 4.);
            json!({"name":name,"aspect":aspect,"background":{"image":store(b.get_ref(),false)?},"layers":[]})
        }
        "json" => serde_json::from_slice(&data)?,
        _ => bail!("Choose a GLB, image or scene JSON"),
    };
    validate(&s)?;
    Ok(s)
}
fn check(v: &V, s: &V) -> Result<()> {
    if let Some(opts) = s["oneOf"].as_array() {
        ensure!(
            opts.iter().any(|o| check(v, o).is_ok()),
            "Invalid layer or background: {}",
            v["type"]
        );
        return Ok(());
    }
    if let Some(opts) = s["enum"].as_array() {
        ensure!(opts.contains(v), "Unrecognized value")
    }
    if let Some(constant) = s.get("const") {
        ensure!(constant == v, "Layer type mismatch")
    }
    match s["type"].as_str() {
        Some("object") => {
            let m = v.as_object().context("Expected object")?;
            if let Some(req) = s["required"].as_array() {
                for k in req {
                    ensure!(m.contains_key(k.as_str().unwrap()), "Missing {k}")
                }
            }
            for (k, x) in m {
                if let Some(spec) = s["properties"].get(k) {
                    check(x, spec).with_context(|| format!("Invalid {k}"))?
                } else if let Some(pattern) = s["patternProperties"].as_object() {
                    ensure!(
                        !k.is_empty() && k.len() <= 6 && k.bytes().all(|b| b.is_ascii_digit()),
                        "Invalid node"
                    );
                    check(x, pattern.values().next().unwrap())?
                } else {
                    bail!("Unknown field {k}")
                }
            }
        }
        Some("array") => {
            let a = v.as_array().context("Expected array")?;
            ensure!(
                (s["minItems"].as_u64().unwrap_or(0)..=s["maxItems"].as_u64().unwrap_or(1000))
                    .contains(&(a.len() as u64)),
                "Invalid array length"
            );
            for x in a {
                check(x, &s["items"])?
            }
        }
        Some("string") => {
            let t = v.as_str().context("Expected string")?;
            ensure!(
                (s["minLength"].as_u64().unwrap_or(0)..=s["maxLength"].as_u64().unwrap_or(1024))
                    .contains(&(t.chars().count() as u64)),
                "String length"
            );
            if s["pattern"].as_str().unwrap_or("").starts_with("^#") {
                ensure!(
                    t.len() == 7
                        && t.starts_with('#')
                        && t[1..].bytes().all(|b| b.is_ascii_hexdigit()),
                    "Expected hex color"
                )
            }
        }
        Some("number" | "integer") => {
            let x = v.as_f64().context("Expected number")?;
            ensure!(
                (s["type"] != "integer" || x.fract() == 0.)
                    && x >= s["minimum"].as_f64().unwrap_or(-1e9)
                    && x <= s["maximum"].as_f64().unwrap_or(1e9),
                "Number outside limits"
            )
        }
        Some("boolean") => ensure!(v.is_boolean(), "Expected switch"),
        _ => {}
    }
    Ok(())
}
pub fn validate(s: &V) -> Result<()> {
    check(s, &SCHEMA)?;
    ensure!(
        !s["name"].as_str().unwrap_or("").trim().is_empty(),
        "Enter a name"
    );
    ensure!(
        layers(s).iter().filter(|l| l["type"] == "world").count() <= 1,
        "One world per scene"
    );
    ensure!(
        layers(s)
            .iter()
            .filter(|l| l["type"] == "landscape")
            .count()
            <= 1,
        "One landscape per scene"
    );
    for l in layers(s).iter().chain([&s["background"]]) {
        if l["type"] == "program" && l["code"] != include_str!("../../examples/koi-pond.py") {
            bail!("This scene uses Python. Open it in the classic GTK edition.")
        }
        for k in ["model", "image"] {
            if let Some(key) = l[k].as_str() {
                ensure!((k == "model") == key.ends_with(".glb"), "Wrong asset type");
                asset(key)?;
            }
        }
    }
    Ok(())
}
pub fn scene_path(id: &str) -> Result<PathBuf> {
    ensure!(safe(id), "Invalid scene ID");
    Ok(home().join("scenes").join(format!("{id}.json")))
}
pub fn read(id: &str) -> Result<V> {
    if let Some(v) = START.get(id) {
        return Ok(v.clone());
    }
    let mut v: V = serde_json::from_slice(&bytes(&scene_path(id)?)?)?;
    validate(&v)?;
    if layers(&v).len() == 1
        && v["background"]["colors"] == json!(["#263051", "#ed9471"])
        && v["layers"][0]["label"] == "3D environment"
    {
        let key = v["layers"][0]["model"].as_str().context("Missing model")?;
        let m = crate::model::Model::load(&bytes(&asset(key)?)?, None)?;
        if m.rig.is_some() && v == m.plain(v["name"].as_str().unwrap(), key) {
            v = m.scene(v["name"].as_str().unwrap(), key);
        }
    }
    Ok(v)
}
pub fn list() -> Vec<(String, V)> {
    let mut items = vec![];
    if let Ok(paths) = fs::read_dir(home().join("scenes")) {
        let mut paths: Vec<_> = paths.flatten().collect();
        paths.sort_by_key(|d| std::cmp::Reverse(d.metadata().ok().and_then(|m| m.modified().ok())));
        for d in paths {
            let p = d.path();
            if p.extension().is_some_and(|e| e == "json") {
                let key = p.file_stem().unwrap_or_default().to_string_lossy();
                if let Ok(s) = read(&key) {
                    items.push((key.to_string(), s))
                }
            }
        }
    }
    for (id, s) in START.as_object().unwrap() {
        items.push((id.clone(), s.clone()))
    }
    items
}
pub fn save(s: &V, replace: Option<&str>) -> Result<String> {
    validate(s)?;
    let id = if let Some(id) = replace {
        ensure!(
            START.get(id).is_none() && scene_path(id)?.is_file(),
            "Choose an existing custom scene"
        );
        id.to_string()
    } else {
        let slug: String = s["name"]
            .as_str()
            .unwrap()
            .to_lowercase()
            .chars()
            .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
            .take(44)
            .collect();
        let slug = slug
            .split('-')
            .filter(|x| !x.is_empty())
            .collect::<Vec<_>>()
            .join("-");
        format!(
            "{}-{:x}",
            if slug.trim_matches('-').is_empty() {
                "scene"
            } else {
                slug.trim_matches('-')
            },
            std::time::UNIX_EPOCH.elapsed()?.as_nanos()
        )
    };
    write(&scene_path(&id)?, &serde_json::to_vec_pretty(s)?)?;
    Ok(id)
}
pub fn library_import(path: &Path) -> Result<String> {
    let s = import(path)?;
    if let Some((k, _)) = list().iter().find(|(_, v)| v == &s) {
        return Ok(k.clone());
    }
    save(&s, None)
}
#[cfg(windows)]
pub fn settings() -> V {
    fs::read(home().join("settings.json"))
        .ok()
        .and_then(|v| serde_json::from_slice::<V>(&v).ok())
        .filter(V::is_object)
        .unwrap_or(json!({}))
}
#[cfg(windows)]
pub fn prefs(v: &V) -> Result<()> {
    write(
        &home().join("settings.json"),
        &serde_json::to_vec_pretty(v)?,
    )
}
#[derive(Clone, Copy, PartialEq)]
pub struct Wind {
    pub seed: u32,
    pub layer: u32,
    bias: f64,
    gust: f64,
}
impl Wind {
    pub fn new(s: &V) -> Self {
        let w = &s["weather"];
        Self {
            layer: 172
                + layers(s)
                    .iter()
                    .position(|l| l["type"] == "world")
                    .unwrap_or(0) as u32,
            seed: w["seed"].as_u64().unwrap_or(42) as _,
            bias: w["wind"].as_f64().unwrap_or(0.15),
            gust: w["gusts"].as_f64().unwrap_or(0.85),
        }
    }
    pub fn simulation_seed(&self) -> u32 {
        self.seed + self.layer
    }
    pub fn velocity(&self, t: f64) -> f32 {
        fn noise(seed: u32, t: f64) -> f64 {
            let r = |mut n: u32| {
                for _ in 0..2 {
                    n = (n ^ (n >> 16)).wrapping_mul(0x45D9F3B)
                }
                (n ^ (n >> 16)) as f64 / 4294967296.
            };
            let k = seed.wrapping_add(t.floor() as u32);
            let f = t.fract();
            (r(k) + (r(k + 1) - r(k)) * f * f * (3. - 2. * f)) * 2. - 1.
        }
        (self.bias
            + self.gust
                * (noise(self.seed, t / 3.5)
                    + 0.45 * noise(self.seed + 200, t / 1.1)
                    + 0.12 * noise(self.seed + 500, t / 0.37))) as f32
    }
}
