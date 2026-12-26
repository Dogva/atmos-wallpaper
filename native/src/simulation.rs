// Stable ABI to the existing fixed-step weather kernels. Never expose raw scene
// buffers to C. Rig sizes and field dimensions are checked before use.
use crate::{gpu::*, library::*, model::*, program};
use anyhow::{ensure, Result};
use glam::{Mat4, Vec3};
use serde_json::Value as V;
use std::{collections::VecDeque, ffi::c_void};
type State = *mut c_void;
#[repr(C)]
struct Layout {
    data: [f32; 357],
    count: i32,
}
#[repr(C)]
struct Params {
    flags: i32,
    values: [f32; 5],
}
extern "C" {
    fn bh_noise(out: *mut u8);
    fn bh_bytes() -> i32;
    fn bh_layout() -> i32;
    fn bh_init(s: State, l: &Layout, seed: u32, t: i32);
    fn bh_step(s: State, p: &Params, wind: f32);
    fn bh_field(s: State, id: i32) -> State;
    fn bh_rings(s: State) -> i32;
    fn bh_particles(s: State, flags: i32) -> i32;
    fn weather_cells(out: *mut u8);
    fn weather_bytes() -> i32;
    fn rig_bytes() -> i32;
    fn weather_init(s: State, l: &Layout, seed: u32);
    fn weather_step(s: State, p: &Params, wind: f32);
    fn weather_field(s: State, id: i32) -> State;
    fn weather_particles(s: State, flags: i32) -> i32;
}
pub struct View {
    pub eye: Vec3,
    pub right: Vec3,
    pub up: Vec3,
    pub back: Vec3,
    pub lens: [f32; 2],
}
impl View {
    pub fn new(m: Mat4, fov: f32, aspect: f32) -> Self {
        Self {
            eye: m.w_axis.truncate(),
            right: m.x_axis.truncate().normalize(),
            up: m.y_axis.truncate().normalize(),
            back: m.z_axis.truncate().normalize(),
            lens: [fov * aspect, fov],
        }
    }
    pub fn vp(&self, span: f32, shift: [f32; 2]) -> Mat4 {
        let mut p = Mat4::perspective_rh_gl(
            2. * self.lens[1].atan(),
            self.lens[0] / self.lens[1],
            span * 0.001,
            span * 120.,
        );
        p.z_axis.x = -shift[0];
        p.z_axis.y = -shift[1];
        let mut view = Mat4::from_cols(
            self.right.extend(0.),
            self.up.extend(0.),
            self.back.extend(0.),
            glam::Vec4::W,
        )
        .transpose();
        view.w_axis = (-view.transform_vector3(self.eye)).extend(1.);
        p * view
    }
    pub fn set(&self, u: &Shader, span: f32, shift: [f32; 2]) {
        u.mat("vp", self.vp(span, shift));
        for (k, v) in [
            ("eye", self.eye),
            ("rightDir", self.right),
            ("upDir", self.up),
            ("backDir", self.back),
        ] {
            u.v(k, &v.to_array())
        }
        for k in ["lens", "aspectFov", "fov"] {
            u.v(k, &self.lens)
        }
        u.v("shift", &shift)
    }
}
struct Key {
    index: i32,
    cover: Vec<f32>,
    air: [f64; 5],
    rows: i32,
}
impl Key {
    fn slot(&self) -> usize {
        self.index.rem_euclid(3) as usize
    }
}
struct Batch {
    vao: u32,
    buffer: u32,
    stride: i32,
}
impl Batch {
    fn new(g: &mut Gpu, slots: i32) -> Self {
        let vao = g.vao();
        let buffer = g.buffer();
        let stride = slots * 16;
        unsafe {
            gl::BindVertexArray(vao);
            gl::BindBuffer(gl::ARRAY_BUFFER, buffer);
            for i in 0..slots {
                gl::EnableVertexAttribArray(i as _);
                gl::VertexAttribPointer(i as _, 4, gl::FLOAT, 0, stride, (i * 16) as _);
                gl::VertexAttribDivisor(i as _, 1)
            }
        }
        Self {
            vao,
            buffer,
            stride,
        }
    }
    unsafe fn draw(&self, count: i32, data: State) {
        gl::BindVertexArray(self.vao);
        gl::BindBuffer(gl::ARRAY_BUFFER, self.buffer);
        gl::BufferData(
            gl::ARRAY_BUFFER,
            (count * self.stride) as _,
            data,
            gl::STREAM_DRAW,
        );
        gl::DrawArraysInstanced(gl::TRIANGLES, 0, 6, count);
    }
}
const SKY: [f32; 4] = [-0.04, -0.05, 1.08, 0.61];
fn volume(g: &mut Gpu, size: i32, pixels: &[u8], rgba: bool) -> u32 {
    let id = g.tex();
    let ty = gl::TEXTURE_3D;
    assert_eq!(
        pixels.len(),
        size.pow(3) as usize * if rgba { 4 } else { 1 }
    );
    unsafe {
        gl::BindTexture(ty, id);
        gl::TexImage3D(
            ty,
            0,
            if rgba { gl::RGBA8 } else { gl::R8 } as _,
            size,
            size,
            size,
            0,
            if rgba { gl::RGBA } else { gl::RED },
            gl::UNSIGNED_BYTE,
            pixels.as_ptr().cast(),
        );
        if rgba {
            gl::GenerateMipmap(ty)
        }
    }
    filter(
        ty,
        gl::TEXTURE_MIN_FILTER,
        if rgba {
            gl::LINEAR_MIPMAP_LINEAR
        } else {
            gl::LINEAR
        },
    );
    filter(ty, gl::TEXTURE_MAG_FILTER, gl::LINEAR);
    id
}
pub struct Simulation {
    pub camera_h: i32,
    sky: [f32; 4],
    view: View,
    layout: Layout,
    state: Vec<u64>,
    tick: Option<i32>,
    keys: VecDeque<Key>,
    seed: u32,
    maps: Vec<(String, u32)>,
    fields: Vec<(u32, i32, i32, i32, u32)>,
    volumes: Vec<(&'static str, u32)>,
    slots: Vec<Target>,
    mist: Target,
    ripples: Target,
    cover: u32,
    uploaded_cover: Option<i32>,
    drops: Batch,
    rings: Batch,
    bloom: Vec<(Target, Target)>,
    last_sky: Option<(f32, bool)>,
}
impl Simulation {
    pub fn new(g: &mut Gpu, m: &Model, w: i32, h: i32, camera_h: i32) -> Result<Self> {
        let p = m.rig.as_ref().unwrap();
        let view = View::new(
            m.nodes[&m.camera.unwrap()].transform,
            (m.fov * 0.5).tan(),
            m.aspect,
        );
        // Keep the lens, horizon and geometry in the original camera coordinates.
        // Add the extra rays to the cloud cache and lift the rain emitters.
        let overhead = (h - camera_h) as f32 / camera_h as f32;
        let mut sky = SKY;
        sky[1] -= overhead;
        sky[3] += overhead;
        let mut layout = Layout {
            data: [0.; 357],
            count: p.drips.len() as _,
        };
        let mut points = vec![];
        for v in [view.eye, view.right, view.back] {
            points.extend(v.to_array())
        }
        points.extend([
            view.lens[0],
            view.lens[1] * (1. - p.shift[1] + 2. * overhead),
        ]);
        for a in [&p.lamps, &p.beams, &p.exhaust, &p.bounds] {
            points.extend(a.iter().flatten().copied())
        }
        points.extend(p.patches.iter().flatten().flatten().copied());
        points.extend(p.drips.iter().flatten().copied());
        if p.version > 1 {
            ensure!(
                points.len() <= 357
                    && points.iter().all(|v| v.is_finite() && v.abs() < 10000.)
                    && view.eye.y > 0.1
                    && view.eye.y < 100.
                    && view.lens[1] > 0.02
                    && view.lens[1] < 5.,
                "Bad camera or emitter"
            );
            layout.data[..points.len()].copy_from_slice(&points)
        }
        let modern = p.version >= 3;
        let (size, len) = unsafe {
            if modern {
                (bh_bytes(), bh_layout())
            } else {
                (weather_bytes(), rig_bytes())
            }
        };
        ensure!(
            len as usize == std::mem::size_of::<Layout>(),
            "Weather ABI mismatch"
        );
        let (mw, mh) = ((w / 2).clamp(2, 960), (camera_h / 2).clamp(2, 540));
        let mut maps = p
            .maps
            .iter()
            .map(|(k, i)| (format!("{k}Map"), m.textures[*i]))
            .collect::<Vec<_>>();
        let mut fields = vec![];
        let mut volumes = vec![];
        let mut slots = vec![];
        let mut bloom = vec![];
        let mut cover = 0;
        let mist = g.target(mw, mh, false, true)?;
        let ripples = g.target((w * 3 / 4).max(2), (camera_h * 3 / 4).max(2), false, true)?;
        let specs: &[(&str, i32, i32, i32, bool)] = if modern {
            &[
                ("joints", 1, 96, 1, true),
                ("windows", 2, 192, 32, false),
                ("plume", 3, 176, 104, false),
            ]
        } else if p.version == 2 {
            &[
                ("air", 0, 160, 64, true),
                ("waves", 1, 384, 240, false),
                ("joints", 2, 96, 1, true),
                ("windows", 3, 192, 32, false),
            ]
        } else {
            &[]
        };
        for &(name, idx, fw, fh, rgba) in specs {
            let tex = g.texture(fw, fh, if rgba { gl::RGBA32F } else { gl::R32F }, None);
            maps.push((name.into(), tex));
            fields.push((tex, idx, fw, fh, if rgba { gl::RGBA } else { gl::RED }))
        }
        if modern {
            let kw = (1660. * (w as f32 / 2560.).clamp(0.4, 1.)).round() as i32;
            let kh = (kw as f32 * sky[3] / sky[2] / m.aspect).round().max(32.) as i32;
            for _ in 0..3 {
                slots.push(g.target(kw, kh, false, true)?);
                mip()
            }
            cover = g.texture(128, 128, gl::R32F, None);
            for axis in [gl::TEXTURE_WRAP_S, gl::TEXTURE_WRAP_T] {
                filter(TEX, axis, gl::REPEAT)
            }
            let mut noise = vec![0; 4 * 128 * 128 * 128];
            unsafe { bh_noise(noise.as_mut_ptr()) };
            volumes.push(("noise", volume(g, 128, &noise, true)));
            maps.push(("ripples".into(), ripples.tex));
            maps.push(("mist".into(), mist.tex));
            if p.version == 3 {
                let (mut x, mut y) = (w / 2, h / 2);
                while x.min(y) >= 8 && bloom.len() < 7 {
                    bloom.push((g.target(x, y, false, true)?, g.target(x, y, false, true)?));
                    x /= 2;
                    y /= 2
                }
            }
        } else if p.version == 2 {
            let tex = g.texture(2560, 1, gl::R32F, None);
            let mut horizon = [0f32; 2560];
            for (i, v) in horizon.iter_mut().enumerate() {
                let x = (i as f32 + 0.5) / 2560.;
                let j = p
                    .horizon
                    .partition_point(|a| a[0] < x)
                    .clamp(1, p.horizon.len() - 1);
                let a = p.horizon[j - 1];
                let b = p.horizon[j];
                *v = a[1] + (b[1] - a[1]) * ((x - a[0]) / (b[0] - a[0])).clamp(0., 1.)
            }
            unsafe {
                gl::TexSubImage2D(
                    TEX,
                    0,
                    0,
                    0,
                    2560,
                    1,
                    gl::RED,
                    gl::FLOAT,
                    horizon.as_ptr().cast(),
                )
            }
            let mut grain = vec![0u8; 64 * 64 * 64];
            let mut seed = 42u32;
            for b in &mut grain {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                *b = (seed >> 24) as u8
            }
            let mut cells = vec![0; 96 * 96 * 96];
            unsafe { weather_cells(cells.as_mut_ptr()) }
            volumes.push(("grain", volume(g, 64, &grain, false)));
            volumes.push(("cells", volume(g, 96, &cells, false)));
            slots.push(g.target(mw, (mh as f32 * 0.48).round().max(2.) as _, false, true)?);
            maps.extend([
                ("horizon".into(), tex),
                ("skyField".into(), slots[0].tex),
                ("mistField".into(), mist.tex),
            ]);
        }
        Ok(Self {
            camera_h,
            sky,
            view,
            layout,
            state: vec![0; (size as usize).div_ceil(8)],
            keys: VecDeque::new(),
            seed: 0,
            tick: None,
            maps,
            volumes,
            fields,
            slots,
            mist,
            ripples,
            cover,
            uploaded_cover: None,
            bloom,
            drops: Batch::new(g, 3),
            rings: Batch::new(g, 2),
            last_sky: None,
        })
    }
    fn advance(&mut self, modern: bool, t: f64, wind: &Wind, l: &V) -> i32 {
        let flags = EFFECTS
            .iter()
            .enumerate()
            .fold(0, |f, (i, k)| f | ((on(l, k) as i32) << i));
        let params = Params {
            flags,
            values: [
                n(l, "density", 1.).clamp(0., 3.),
                n(l, "humidity", 0.72),
                n(l, "idle", 1.),
                n(l, "streetlight_power", 1.),
                n(l, "headlight_power", 1.),
            ],
        };
        let target = if flags == 0 {
            0
        } else {
            (t * 60. + 1e-5) as i32
        };
        // Multiple draws can land on one fixed simulation step. The field
        // textures already match the kernel until it advances or resets.
        if self.tick == Some(target) && self.seed == wind.simulation_seed() {
            return flags;
        }
        let s = self.state.as_mut_ptr().cast();
        unsafe {
            if self.seed != wind.simulation_seed()
                || self.tick.is_none_or(|a| target < a || target - a > 1800)
            {
                let start = if modern {
                    if target <= 1800 {
                        -360
                    } else {
                        target - 360
                    }
                } else if target <= 1800 {
                    -90
                } else {
                    target - 240
                };
                self.seed = wind.simulation_seed();
                self.tick = Some(start);
                self.keys.clear();
                self.uploaded_cover = None;
                if modern {
                    bh_init(s, &self.layout, wind.simulation_seed(), start)
                } else {
                    weather_init(
                        s,
                        &self.layout,
                        wind.simulation_seed() + start.max(0) as u32,
                    )
                }
            }
            for i in self.tick.unwrap()..=target {
                if modern && i % 120 == 0 && self.keys.back().is_none_or(|k| k.index != i / 120) {
                    if self.keys.len() == 3 {
                        self.keys.pop_front();
                    }
                    let air = *bh_field(s, 6).cast::<[f64; 5]>();
                    let cover = std::slice::from_raw_parts(bh_field(s, 0).cast::<f32>(), 128 * 128)
                        .to_vec();
                    self.keys.push_back(Key {
                        index: i / 120,
                        air,
                        cover,
                        rows: 0,
                    });
                }
                if i < target {
                    let speed = wind.velocity(i.max(0) as f64 / 60.);
                    if modern {
                        bh_step(s, &params, speed)
                    } else {
                        weather_step(s, &params, speed)
                    }
                }
            }
            self.tick = Some(target);
            for &(tex, id, w, h, fmt) in &self.fields {
                bind(0, tex);
                gl::TexSubImage2D(
                    TEX,
                    0,
                    0,
                    0,
                    w,
                    h,
                    fmt,
                    gl::FLOAT,
                    if modern {
                        bh_field(s, id)
                    } else {
                        weather_field(s, id)
                    },
                )
            }
        }
        flags
    }
    pub fn draw(
        &mut self,
        g: &mut Gpu,
        m: &Model,
        l: &V,
        t: f64,
        wind: &Wind,
        dst: Target,
    ) -> Result<()> {
        let p = m.rig.as_ref().unwrap();
        let modern = p.version >= 3;
        let baked = p.version == 4;
        let flags = if p.version > 1 {
            self.advance(modern, t, wind, l)
        } else {
            0
        };
        let s = self.state.as_mut_ptr().cast();
        let humidity = n(l, "humidity", 0.72);
        let mut power = [0.; 4];
        let mut air = [0.; 4];
        let mut travel = 0.;
        let mut now = [0.; 2];
        let mut phase = 0.;
        let mut textures = self
            .maps
            .iter()
            .map(|(k, id)| (k.as_str(), *id))
            .collect::<Vec<_>>();
        let empty = g.empty;
        for (i, (_, id)) in self.volumes.iter().enumerate() {
            unsafe {
                gl::ActiveTexture(gl::TEXTURE15 - i as u32);
                gl::BindTexture(gl::TEXTURE_3D, *id)
            }
        }
        if modern {
            unsafe {
                power = *bh_field(s, 7).cast::<[f32; 4]>();
                let a = *bh_field(s, 6).cast::<[f64; 5]>();
                let f = *bh_field(s, 9).cast::<[f32; 3]>();
                air = [f[0], f[1], f[2], (a[4] % 1000.) as _];
                travel = a[3] as _
            }
            phase = (self.tick.unwrap() % 120) as f32 / 120.;
            let stamp = Some((humidity, on(l, "clouds")));
            for (j, k) in self.keys.iter_mut().enumerate() {
                let slot = self.slots[k.slot()];
                if self.last_sky != stamp {
                    k.rows = 0
                }
                let rows = if j < 2 {
                    slot.h
                } else {
                    (slot.h as f32 * phase).ceil() as i32
                };
                if rows <= k.rows {
                    continue;
                }
                unsafe {
                    gl::BindFramebuffer(gl::FRAMEBUFFER, slot.fbo);
                    gl::Viewport(0, 0, slot.w, slot.h);
                    gl::Disable(gl::DEPTH_TEST);
                    gl::Disable(gl::BLEND);
                    gl::Enable(gl::SCISSOR_TEST);
                    gl::Scissor(0, k.rows, slot.w, rows - k.rows);
                    bind(0, self.cover);
                    // A cloud key is shaded over two seconds of row batches.
                    // All of those draws use the same coverage map.
                    if self.uploaded_cover != Some(k.index) {
                        gl::TexSubImage2D(
                            TEX,
                            0,
                            0,
                            0,
                            128,
                            128,
                            gl::RED,
                            gl::FLOAT,
                            k.cover.as_ptr().cast(),
                        );
                        self.uploaded_cover = Some(k.index);
                    }
                    gl::BindVertexArray(empty)
                }
                let u = program!(g, "screen.vert", "bluehour/sky.frag");
                u.v("frame", &self.sky);
                u.v("lens", &self.view.lens);
                u.f("horizon", (1. - p.shift[1]) * 0.5);
                u.i("noise", 15);
                u.i("cover", 0);
                u.b("clouds", on(l, "clouds"));
                u.v("drift", &[k.air[0] as _, 0., k.air[1] as _]);
                u.f("evolve", k.air[2] as _);
                u.f("humidity", humidity);
                screen();
                unsafe { gl::Disable(gl::SCISSOR_TEST) }
                k.rows = rows;
                if rows == slot.h {
                    bind(0, slot.tex);
                    mip()
                }
            }
            self.last_sky = stamp;
            for (j, x) in now.iter_mut().enumerate() {
                let a = self.keys[0].air[j];
                *x = (a + (self.keys[1].air[j] - a) * phase as f64) as f32;
            }
            for (i, k) in ["keyA", "keyB"].iter().enumerate() {
                textures.push((k, self.slots[self.keys[i].slot()].tex))
            }
        } else if p.version == 2 {
            unsafe {
                power = *weather_field(s, 4).cast::<[f32; 4]>();
                let a = *weather_field(s, 6).cast::<[f32; 6]>();
                air = [a[0], a[2], a[3], a[4]]
            }
        }
        for (i, v) in power.iter_mut().enumerate() {
            if !on(l, if i < 2 { "streetlights" } else { "lights" }) {
                *v = 0.
            }
        }
        let common = |u: &Shader| {
            self.view.set(u, 16., p.shift);
            u.b("baked", baked);
            u.f("horizon", (1. - p.shift[1]) * 0.5);
            u.f("humidity", humidity);
            u.v("resolution", &[dst.w as _, self.camera_h as _]);
            u.f(
                "extraSky",
                (dst.h - self.camera_h) as f32 / self.camera_h as f32,
            );
            u.v("frame", &self.sky);
            u.v("power", &power);
            u.v("airState", &air);
            u.v("cloudAtmos", &now);
            u.f("travel", travel);
            u.f("keyMix", phase);
            if modern {
                for (i, name) in ["sinceA", "sinceB"].iter().enumerate() {
                    let a = self.keys[i].air;
                    u.v(name, &[now[0] - a[0] as f32, 0., now[1] - a[1] as f32]);
                }
            }
            let density = n(l, "density", 1.);
            u.f(
                "rainRate",
                if on(l, "rain") {
                    (density * if modern { 1. + 0.42 * air[2] } else { 1. }).max(0.)
                } else {
                    0.
                },
            );
            if let Some(x) = p.exhaust.first() {
                u.v("outlet", x)
            }
            for (i, (name, _)) in textures.iter().enumerate() {
                u.i(name, i as _)
            }
            for (i, (name, _)) in self.volumes.iter().enumerate() {
                u.i(name, 15 - i as i32)
            }
            for name in EFFECTS {
                u.b(name, on(l, name))
            }
            if p.version > 1 {
                for (i, pos) in p.lamps.iter().chain(&p.beams).enumerate() {
                    u.v(&format!("sourcePos[{i}]"), pos);
                    u.v(&format!("spot[{i}]"), &p.spots[i]);
                }
            } else {
                u.f("skyEdge", p.sky_edge);
                u.f("t", t as f32);
                u.f("bend", if on(l, "wind") { wind.velocity(t) } else { 0. });
                u.f(
                    "travel",
                    if on(l, "wind") {
                        wind.velocity(t) * t as f32
                    } else {
                        0.
                    },
                );
                u.f("density", density);
                u.f("seed", wind.simulation_seed() as _);
                if p.exhaust.len() == 2 {
                    u.v("flow", &p.exhaust[1])
                } else {
                    u.b("exhaust", false)
                }
            }
        };
        if modern {
            self.ripples.begin(empty);
            let count = if on(l, "water") {
                unsafe { bh_rings(s) }
            } else {
                0
            };
            if count > 0 {
                common(program!(g, "bluehour/ripple.vert", "bluehour/ripple.frag"));
                unsafe {
                    gl::Enable(gl::BLEND);
                    gl::BlendFunc(gl::ONE, gl::ONE);
                    self.rings.draw(count, bh_field(s, 5))
                }
            }
        }
        for (i, (_, tex)) in textures.iter().enumerate() {
            bind(i, *tex)
        }
        if p.version == 2 {
            self.slots[0].begin(empty);
            common(program!(g, "screen.vert", "cloudbank.frag"));
            screen();
        }
        if p.version > 1 {
            self.mist.begin(empty);
            let u = if modern {
                program!(g, "screen.vert", "bluehour/mist.frag")
            } else {
                program!(g, "screen.vert", "mist.frag")
            };
            common(u);
            screen();
        }
        dst.begin(empty);
        unsafe { gl::Enable(gl::DEPTH_TEST) }
        let u = match p.version {
            4 => program!(g, "bluehour/scene.vert", "bluehour/cycles.frag"),
            3 => program!(g, "bluehour/scene.vert", "bluehour/scene.frag"),
            2 => program!(g, "storm.vert", "storm.frag"),
            _ => program!(g, "projection.vert", "projection.frag"),
        };
        common(u);
        if dst.h > self.camera_h {
            // The photo ends at the top of the calibrated frame. Only shade
            // additional sky rays in the uncovered strip, without writing depth.
            unsafe {
                gl::Disable(gl::DEPTH_TEST);
                gl::Viewport(0, self.camera_h, dst.w, dst.h - self.camera_h);
            }
            u.i("surface", 3);
            screen();
            unsafe {
                gl::Viewport(0, 0, dst.w, self.camera_h);
                gl::Enable(gl::DEPTH_TEST);
            }
        }
        for (role, i) in p
            .surfaces
            .iter()
            .copied()
            .chain((p.version == 2).then_some(p.tree_mesh))
            .enumerate()
        {
            let node = &m.nodes[&i];
            u.i("surface", role as _);
            u.mat("model", node.transform);
            for part in &m.meshes[node.mesh.unwrap()] {
                part.draw()
            }
        }
        unsafe {
            gl::Viewport(0, 0, dst.w, dst.h);
            gl::Enable(gl::BLEND);
            gl::DepthMask(0);
            gl::BlendFunc(if modern { gl::ONE } else { gl::SRC_ALPHA }, gl::ONE)
        }
        if p.version > 1 {
            let count = unsafe {
                if modern {
                    bh_particles(s, flags)
                } else {
                    weather_particles(s, flags)
                }
            };
            if count > 0 {
                let u = if modern {
                    program!(g, "bluehour/drop.vert", "bluehour/drop.frag")
                } else {
                    program!(g, "stormdrop.vert", "stormdrop.frag")
                };
                common(u);
                unsafe {
                    self.drops.draw(
                        count,
                        if modern {
                            bh_field(s, 4)
                        } else {
                            weather_field(s, 5)
                        },
                    )
                }
            }
        } else {
            let u = program!(g, "shower.vert", "shower.frag");
            common(u);
            unsafe { gl::BindVertexArray(empty) }
            for (k, list) in [("lamp", &p.lamps), ("beam", &p.beams)] {
                u.i(&format!("{k}Count"), list.len() as _);
                for (i, v) in list.iter().enumerate() {
                    u.v(&format!("{k}[{i}]"), v)
                }
            }
            u.i("patchPointCount", (p.patches.len() * 4) as _);
            for (i, v) in p.patches.iter().flatten().enumerate() {
                u.v(&format!("patchPoint[{i}]"), v)
            }
            u.i("dripCount", p.drips.len() as _);
            for (i, v) in p.drips.iter().enumerate() {
                u.v(&format!("drip[{i}]"), v)
            }
            for (kind, num) in [
                14700,
                2840,
                710,
                if p.patches.is_empty() { 0 } else { 350 },
                p.drips.len(),
                p.lamps.len() * 21,
                if p.patches.is_empty() { 0 } else { 70 },
            ]
            .iter()
            .enumerate()
            {
                if on(l, if kind == 5 { "fireflies" } else { "rain" }) {
                    u.i("kind", kind as _);
                    unsafe {
                        gl::DrawArrays(
                            gl::TRIANGLES,
                            0,
                            6 * (*num as f32 * n(l, "density", 1.)) as i32,
                        )
                    }
                }
            }
        }
        unsafe {
            gl::DepthMask(1);
            gl::ActiveTexture(gl::TEXTURE0)
        }
        Ok(())
    }
    pub fn bloom(&self, g: &mut Gpu, scene: Target, out: Target) -> Result<bool> {
        if self.bloom.len() < 2 {
            return Ok(false);
        }
        let empty = g.empty;
        let u = program!(g, "screen.vert", "bluehour/bloom.frag");
        let blur = |dst: Target, src: Target, stage: i32, add: bool| {
            if !add {
                dst.begin(empty)
            } else {
                unsafe {
                    gl::Enable(gl::BLEND);
                    gl::BlendFunc(1, 1)
                }
            }
            bind(0, src.tex);
            u.i("source", 0);
            u.i("stage", stage);
            let k = if stage < 2 { 0.5 } else { 1. };
            u.v("texel", &[k / src.w as f32, k / src.h as f32]);
            screen()
        };
        let mut src = scene;
        for (i, (down, _)) in self.bloom.iter().enumerate() {
            blur(*down, src, (i > 0) as _, false);
            src = *down
        }
        for (down, up) in self.bloom.iter().rev().skip(1) {
            blur(*up, *down, 2, false);
            blur(*up, src, 2, true);
            src = *up
        }
        out.begin(empty);
        let u = program!(g, "screen.vert", "bluehour/finish.frag");
        u.i("scene", 0);
        u.i("glow", 1);
        bind(1, src.tex);
        bind(0, scene.tex);
        screen();
        Ok(true)
    }
}
