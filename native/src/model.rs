use crate::{gpu::*, library::*};
use anyhow::{bail, ensure, Context, Result};
use glam::{Mat4, Quat, Vec3, Vec4};
use serde::Deserialize;
use serde_json::{json, Value as V};
use std::collections::BTreeMap;
pub const MODES: [&str; 8] = [
    "static", "wind", "water", "light", "float", "spin", "freeze", "hidden",
];
#[derive(Deserialize, Default)]
#[serde(default, rename_all = "camelCase")]
pub struct Rig {
    pub version: u32,
    pub maps: BTreeMap<String, usize>,
    pub surfaces: Vec<usize>,
    pub shift: [f32; 2],
    pub sky_edge: f32,
    pub lamps: Vec<[f32; 3]>,
    pub beams: Vec<[f32; 3]>,
    pub spots: Vec<[f32; 4]>,
    pub bounds: Vec<[f32; 3]>,
    pub exhaust: Vec<[f32; 3]>,
    pub patches: Vec<[[f32; 3]; 4]>,
    pub drips: Vec<[f32; 4]>,
    pub horizon: Vec<[f32; 2]>,
    pub tree_mesh: usize,
    pub weather: V,
}
pub struct Part {
    vao: u32,
    count: i32,
    pub base: [f32; 4],
    pub emission: [f32; 3],
    pub rough: f32,
    pub cutoff: f32,
    pub tex: u32,
}
impl Part {
    pub fn draw(&self) {
        unsafe {
            gl::BindVertexArray(self.vao);
            gl::DrawElements(
                gl::TRIANGLES,
                self.count,
                gl::UNSIGNED_INT,
                std::ptr::null(),
            )
        }
    }
}
pub struct Node {
    pub name: String,
    pub mode: String,
    pub mesh: Option<usize>,
    pub parent: Option<usize>,
    base: Mat4,
    pub transform: Mat4,
    pub light: Option<(f32, [f32; 3])>,
    tracks: Vec<Track>,
}
struct Track {
    field: u8,
    times: Vec<f32>,
    values: Vec<Vec4>,
    step: bool,
}
pub struct Model {
    pub nodes: BTreeMap<usize, Node>,
    pub order: Vec<usize>,
    pub camera: Option<usize>,
    pub aspect: f32,
    pub fov: f32,
    pub meshes: Vec<Vec<Part>>,
    pub textures: Vec<u32>,
    pub rig: Option<Rig>,
    pub bounds: Vec<(Vec3, Vec3)>,
    pub center: Vec3,
    pub radius: f32,
    pub duration: f32,
}
impl Model {
    pub fn plain(&self, name: &str, key: &str) -> V {
        json!({"name":name,"aspect":if (self.aspect-16./9.).abs()<1e-6{16./9.}else{self.aspect as f64},"background":{"colors":["#263051","#ed9471"]},"layers":[{"type":"world","model":key,"label":"3D environment"}]})
    }
    pub fn scene(&self, name: &str, key: &str) -> V {
        let mut s = self.plain(name, key);
        if let Some(p) = &self.rig {
            s["background"] = json!({"colors":["#0e1c36","#05070e"]});
            s["focus"] = json!(0.74);
            s["weather"] = json!({"seed":920,"wind":0.21,"gusts":0.74});
            if let Some(w) = p.weather.as_object() {
                for (k, v) in w {
                    s["weather"][k] = v.clone()
                }
            }
            s["layers"][0] = json!({"type":"world","model":key,"label":if p.version==1{"Projected scene"}else{"Live simulation"},"rain":true,"fireflies":true});
        }
        s
    }
    pub fn objects(&self) -> V {
        let nodes = self
            .nodes
            .iter()
            .map(|(i, n)| json!({"index":i,"name":n.name,"mode":n.mode,"mesh":n.mesh}))
            .collect::<Vec<_>>();
        json!({"nodes":nodes,"camera":self.camera,"duration":self.duration,"point_lights":self.nodes.values().filter(|n|n.light.is_some()).count(),"projection":self.rig.as_ref().map(|p|p.version),"controls":if self.rig.is_some(){&EFFECTS[..]}else{&WORLD[..]}})
    }
    pub fn load(data: &[u8], mut gpu: Option<&mut Gpu>) -> Result<Self> {
        let doc = gltf::Gltf::from_slice(data).context("Expected an uncompressed Blender GLB")?;
        let blob = doc.blob.as_deref().context("Use an embedded GLB")?;
        ensure!(
            doc.buffers().len() == 1
                && doc
                    .buffers()
                    .all(|b| matches!(b.source(), gltf::buffer::Source::Bin)
                        && b.length() <= blob.len()),
            "External buffers are unsupported"
        );
        for v in doc.views() {
            ensure!(
                v.offset().saturating_add(v.length()) <= blob.len(),
                "Invalid buffer view"
            )
        }
        for a in doc.accessors() {
            ensure!(
                a.sparse().is_none() && a.count() > 0 && a.count() <= 6_000_000,
                "Invalid accessor"
            );
            let v = a.view().context("Missing accessor data")?;
            let stride = v.stride().unwrap_or(a.size());
            ensure!(
                stride >= a.size()
                    && stride <= 256
                    && a.offset()
                        .saturating_add((a.count() - 1) * stride + a.size())
                        <= v.length(),
                "Invalid attribute range"
            )
        }
        let scene = doc
            .default_scene()
            .or_else(|| doc.scenes().next())
            .context("No scene")?;
        let extras: V = serde_json::from_str(scene.extras().as_ref().map_or("{}", |v| v.get()))?;
        let rig: Option<Rig> = extras
            .get("driftProjection")
            .map(|p| serde_json::from_value(p.clone()))
            .transpose()?;
        let mut nodes = BTreeMap::<usize, Node>::new();
        let mut order = vec![];
        let mut camera = None;
        let (mut fov, mut aspect) = (0.77, 16. / 9.);
        let mut stack: Vec<_> = scene.nodes().map(|n| (n, None, 0)).collect();
        stack.reverse();
        while let Some((node, parent, depth)) = stack.pop() {
            let i = node.index();
            ensure!(
                depth < 128 && !nodes.contains_key(&i) && nodes.len() < 10000,
                "Invalid hierarchy"
            );
            let base = Mat4::from_cols_array_2d(&node.transform().matrix());
            let transform = parent.map_or(base, |p| nodes[&p].transform * base);
            ensure!(transform.is_finite(), "Invalid transform");
            let name = node.name().unwrap_or("Object").to_owned();
            let prefix = name.split(['_', '.']).next().unwrap().to_lowercase();
            let mode = if MODES.contains(&prefix.as_str()) {
                prefix
            } else {
                "static".into()
            };
            if let (None, Some(cam)) = (camera, node.camera()) {
                if let gltf::camera::Projection::Perspective(c) = cam.projection() {
                    camera = Some(i);
                    fov = c.yfov().clamp(0.1, 2.7);
                    aspect = c.aspect_ratio().unwrap_or(aspect).clamp(0.3, 4.)
                }
            }
            let light = node
                .light()
                .filter(|l| matches!(l.kind(), gltf::khr_lights_punctual::Kind::Point))
                .map(|l| ((l.intensity() / 3500.).clamp(0., 100.), l.color()));
            nodes.insert(
                i,
                Node {
                    name,
                    mode,
                    mesh: node.mesh().map(|m| m.index()),
                    base,
                    transform,
                    parent,
                    light,
                    tracks: vec![],
                },
            );
            order.push(i);
            let children: Vec<_> = node.children().map(|c| (c, Some(i), depth + 1)).collect();
            stack.extend(children.into_iter().rev());
        }
        ensure!(doc.images().len() <= 64, "Too many images");
        if let Some(r) = &rig {
            ensure!(
                (1..=4).contains(&r.version)
                    && camera.is_some()
                    && r.surfaces.len() == 3
                    && r.surfaces
                        .iter()
                        .all(|i| nodes.get(i).is_some_and(|n| n.mesh.is_some())),
                "Unsupported camera rig"
            );
            ensure!(
                r.shift.iter().all(|x| x.abs() < 1.)
                    && r.drips.len() <= 64
                    && r.lamps.len() <= 8
                    && r.beams.len() <= 8
                    && r.patches.len() <= 16
                    && matches!(r.exhaust.len(), 0 | 2),
                "Invalid emitters"
            );
            if r.version > 1 {
                ensure!(
                    r.lamps.len() == 2
                        && r.beams.len() == 2
                        && r.spots.len() == 4
                        && r.bounds.len() == 4
                        && r.exhaust.len() == 2
                        && r.patches.len() == 5,
                    "Invalid simulation layout"
                )
            }
            if r.version == 2 {
                ensure!(
                    nodes.get(&r.tree_mesh).is_some_and(|n| n.mesh.is_some())
                        && (2..=1024).contains(&r.horizon.len())
                        && r.horizon.windows(2).all(|a| a[0][0] < a[1][0]),
                    "Invalid canopy"
                )
            }
            let names: &[&str] = match r.version {
                4 => &[
                    "back",
                    "front",
                    "head",
                    "sheen",
                    "mask",
                    "motion",
                    "headAtlas",
                    "streetAtlas",
                ],
                3 => &["back", "front", "head", "sheen", "mask", "motion", "shell"],
                2 => &["plate", "sky", "canopy", "mask", "flex"],
                _ => &["plate", "sky", "canopy", "mask", "flex", "lamps", "beams"],
            };
            ensure!(
                r.maps.len() == names.len()
                    && names
                        .iter()
                        .all(|&k| r.maps.get(k).is_some_and(|i| *i < doc.images().len())),
                "Missing lighting pass"
            );
        }
        let mut textures = vec![];
        let mut pixels = 0;
        for im in doc.images() {
            let gltf::image::Source::View { view, .. } = im.source() else {
                bail!("Use embedded images")
            };
            let mut tex = 0;
            if let Some(g) = gpu.as_deref_mut() {
                let img = decode(&blob[view.offset()..view.offset() + view.length()])?;
                pixels += img.width() * img.height();
                ensure!(pixels <= 48_000_000, "Texture limit exceeded");
                let linear = rig.as_ref().is_some_and(|p| {
                    ["mask", "motion", "shell", "flex"]
                        .iter()
                        .any(|&k| p.maps.get(k) == Some(&im.index()))
                });
                tex = g.texture(
                    img.width() as _,
                    img.height() as _,
                    if linear { gl::RGBA8 } else { gl::SRGB8_ALPHA8 },
                    Some(&img),
                );
                if rig.is_some() {
                    clamp()
                }
            }
            textures.push(tex)
        }
        let mut bounds = vec![];
        let mut meshes = vec![];
        let mut total = 0;
        for m in doc.meshes() {
            let (mut lo, mut hi) = (Vec3::splat(f32::MAX), Vec3::splat(f32::MIN));
            let mut parts = vec![];
            for p in m.primitives() {
                ensure!(
                    p.mode() == gltf::mesh::Mode::Triangles,
                    "Expected triangle meshes"
                );
                let bb = p.bounding_box();
                lo = lo.min(bb.min.into());
                hi = hi.max(bb.max.into());
                let r = p.reader(|_| Some(blob));
                let pos = r.read_positions().context("No positions")?;
                let n = pos.len();
                let idx: Vec<u32> = r
                    .read_indices()
                    .map_or_else(|| (0..n as u32).collect(), |x| x.into_u32().collect());
                total += idx.len();
                ensure!(
                    total <= 6_000_000
                        && idx.len().is_multiple_of(3)
                        && idx.iter().all(|i| (*i as usize) < n),
                    "Invalid mesh indices or too many triangles"
                );
                let mut vao = 0;
                if let Some(g) = gpu.as_deref_mut() {
                    vao = g.vao();
                    unsafe {
                        gl::BindVertexArray(vao);
                        gl::BindBuffer(gl::ELEMENT_ARRAY_BUFFER, g.buffer());
                    }
                    upload(gl::ELEMENT_ARRAY_BUFFER, bytemuck::cast_slice(&idx));
                    let mut attr = |slot: u32, dim: usize, bytes: &[u8]| -> Result<()> {
                        ensure!(bytes.len() == n * dim * 4, "Mismatched vertex counts");
                        unsafe {
                            gl::BindBuffer(gl::ARRAY_BUFFER, g.buffer());
                            upload(gl::ARRAY_BUFFER, bytes);
                            gl::EnableVertexAttribArray(slot);
                            gl::VertexAttribPointer(
                                slot,
                                dim as _,
                                gl::FLOAT,
                                0,
                                0,
                                std::ptr::null(),
                            )
                        }
                        Ok(())
                    };
                    attr(0, 3, bytemuck::cast_slice(&pos.collect::<Vec<_>>()))?;
                    if let Some(a) = r.read_normals() {
                        attr(1, 3, bytemuck::cast_slice(&a.collect::<Vec<_>>()))?
                    }
                    if let Some(a) = r.read_tex_coords(0) {
                        attr(
                            2,
                            2,
                            bytemuck::cast_slice(&a.into_f32().collect::<Vec<_>>()),
                        )?
                    }
                    if let Some(a) = r.read_colors(0) {
                        attr(
                            3,
                            4,
                            bytemuck::cast_slice(&a.into_rgba_f32().collect::<Vec<_>>()),
                        )?
                    }
                }
                let mat = p.material();
                let b = mat.pbr_metallic_roughness();
                parts.push(Part {
                    vao,
                    count: idx.len() as _,
                    base: b.base_color_factor(),
                    emission: mat.emissive_factor(),
                    rough: b.roughness_factor(),
                    tex: b
                        .base_color_texture()
                        .map_or(0, |x| textures[x.texture().source().index()]),
                    cutoff: if mat.alpha_mode() == gltf::material::AlphaMode::Mask {
                        mat.alpha_cutoff().unwrap_or(0.5)
                    } else {
                        0.05
                    },
                });
            }
            meshes.push(parts);
            bounds.push((lo, hi))
        }
        let (mut low, mut high) = (Vec3::splat(f32::MAX), Vec3::splat(f32::MIN));
        let mut drawn = 0i64;
        for node in nodes.values() {
            if let Some(m) = node.mesh {
                drawn += meshes[m].iter().map(|p| p.count as i64).sum::<i64>();
                let (a, b) = bounds[m];
                for x in [a.x, b.x] {
                    for y in [a.y, b.y] {
                        for z in [a.z, b.z] {
                            let pt = node.transform.transform_point3(Vec3::new(x, y, z));
                            low = low.min(pt);
                            high = high.max(pt)
                        }
                    }
                }
            }
        }
        ensure!(
            (1..=6_000_000).contains(&drawn),
            "No visible mesh or scene too large"
        );
        let mut duration = 0f32;
        for anim in doc.animations() {
            for ch in anim.channels() {
                use gltf::animation::{util::ReadOutputs::*, Interpolation};
                let Some(node) = nodes.get_mut(&ch.target().node().index()) else {
                    continue;
                };
                let r = ch.reader(|_| Some(blob));
                let times = r
                    .read_inputs()
                    .context("Animation times")?
                    .collect::<Vec<_>>();
                ensure!(
                    !times.is_empty() && times.windows(2).all(|x| x[1] > x[0]),
                    "Invalid track"
                );
                duration = duration.max(*times.last().unwrap());
                let (field, mut values): (u8, Vec<Vec4>) =
                    match r.read_outputs().context("Animation values")? {
                        Translations(a) => (0, a.map(|v| Vec3::from(v).extend(0.)).collect()),
                        Scales(a) => (1, a.map(|v| Vec3::from(v).extend(0.)).collect()),
                        Rotations(a) => (2, a.into_f32().map(Vec4::from).collect()),
                        _ => continue,
                    };
                let interp = ch.sampler().interpolation();
                if interp == Interpolation::CubicSpline {
                    values = values.into_iter().skip(1).step_by(3).collect()
                }
                ensure!(values.len() == times.len(), "Animation count mismatch");
                node.tracks.push(Track {
                    times,
                    field,
                    values,
                    step: interp == Interpolation::Step,
                });
            }
        }
        Ok(Self {
            camera,
            aspect,
            fov,
            nodes,
            meshes,
            order,
            textures,
            rig,
            bounds,
            center: (low + high) * 0.5,
            radius: (low.distance(high) * 0.5).max(0.001),
            duration,
        })
    }
    pub fn pose(&mut self, t: f32, l: &V) -> BTreeMap<usize, String> {
        let mut modes = BTreeMap::new();
        for &i in &self.order {
            let node = &self.nodes[&i];
            let mut mode = l["objects"][i.to_string()]
                .as_str()
                .unwrap_or(&node.mode)
                .to_owned();
            if node
                .parent
                .is_some_and(|p| modes.get(&p).map(String::as_str) == Some("hidden"))
            {
                mode = "hidden".into()
            }
            let mut local = node.base;
            if mode != "freeze"
                && on(l, "animation")
                && !node.tracks.is_empty()
                && self.duration > 0.
            {
                let (mut s, mut r, mut p) = local.to_scale_rotation_translation();
                let now = t % self.duration;
                for a in &node.tracks {
                    let j = a.times.partition_point(|v| *v <= now).saturating_sub(1);
                    let mut v = a.values[j];
                    if !a.step && j + 1 < a.times.len() {
                        let mut w = a.values[j + 1];
                        if a.field == 2 && w.dot(v) < 0. {
                            w = -w
                        }
                        v = v.lerp(
                            w,
                            ((now - a.times[j]) / (a.times[j + 1] - a.times[j])).max(0.),
                        )
                    }
                    match a.field {
                        0 => p = v.truncate(),
                        1 => s = v.truncate(),
                        _ => r = Quat::from_array(v.normalize().to_array()),
                    }
                }
                local = Mat4::from_scale_rotation_translation(s, r, p)
            }
            if mode == "spin" && on(l, "spin") {
                local *= Mat4::from_rotation_y(t * 0.9)
            }
            let mut mat = node
                .parent
                .map_or(local, |p| self.nodes[&p].transform * local);
            if mode == "float" && on(l, "float") {
                mat.w_axis.y += (t * 1.35).sin() * self.radius * 0.00035
            }
            self.nodes.get_mut(&i).unwrap().transform = mat;
            modes.insert(i, mode);
        }
        modes
    }
}
