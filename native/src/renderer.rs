use crate::{framing::Framing, gpu::*, library::*, model::*, program, simulation::*};
use anyhow::{ensure, Result};
use glam::{Mat4, Vec3};
use serde_json::Value as V;
pub struct Renderer {
    layers: crate::layers::Layers,
    pub g: Gpu,
    pub model: Option<Model>,
    sim: Option<Simulation>,
    scene: Target,
    mirror: Option<Target>,
    pub out: Target,
    wind: Wind,
    distance: f64,
    steps: i32,
}
impl Renderer {
    pub fn new(s: &V, w: i32, h: i32) -> Result<Self> {
        Self::build(s, w, h, None)
    }
    pub fn for_display(
        s: &V,
        framing: Framing,
        screen: (i32, i32),
        low_impact: bool,
    ) -> Result<Self> {
        let (w, h) = framing.render_size(s, screen, low_impact);
        Self::build(s, w, h, Some((framing, screen, low_impact && moving(s))))
    }
    fn build(
        s: &V,
        mut w: i32,
        mut h: i32,
        display: Option<(Framing, (i32, i32), bool)>,
    ) -> Result<Self> {
        validate(s)?;
        ensure!(
            w > 0 && h > 0 && w <= 8192 && h <= 8192,
            "Invalid dimensions"
        );
        let mut g = Gpu::new();
        let mut model = None;
        let (mut sim, mut mirror) = (None, None);
        if let Some(l) = world(s) {
            let data = bytes(&asset(l["model"].as_str().unwrap())?)?;
            let m = Model::load(&data, Some(&mut g))?;
            if m.rig.is_some() {
                let mut camera_h = h;
                if let Some((framing, screen, limited)) = display {
                    if m.rig.as_ref().is_some_and(|p| p.version >= 3)
                        && (n(s, "aspect", 0.) - m.aspect).abs() < 0.001
                    {
                        (w, h, camera_h) = framing.sky_size((w, h), screen, limited);
                    }
                }
                sim = Some(Simulation::new(&mut g, &m, w, h, camera_h)?)
            } else {
                mirror = Some(g.target((w / 2).max(1), (h / 2).max(1), true, true)?)
            }
            model = Some(m)
        }
        let out = g.target(w, h, false, false)?;
        // Photos and 2D effects need no HDR scene or depth buffer.
        let scene = if model.is_some() {
            g.target(w, h, true, true)?
        } else {
            out
        };
        Ok(Self {
            layers: Default::default(),
            g,
            model,
            sim,
            scene,
            mirror,
            out,
            wind: Wind::new(s),
            distance: 0.,
            steps: 0,
        })
    }
    pub fn frame(&mut self, s: &V, t: f64) -> Result<Target> {
        ensure!(
            t.is_finite() && (0.0..=30000000.).contains(&t),
            "Invalid time"
        );
        let g = &mut self.g;
        let src = self.scene;
        let out = self.out;
        let wind = Wind::new(s);
        if self.wind.velocity(0.) != wind.velocity(0.) || self.wind.seed != wind.seed {
            self.steps = 0;
            self.distance = 0.;
        }
        self.wind = wind;
        unsafe {
            gl::ActiveTexture(gl::TEXTURE0);
            gl::Disable(gl::FRAMEBUFFER_SRGB);
            gl::Disable(gl::CULL_FACE);
            gl::Disable(gl::SCISSOR_TEST);
            gl::BlendEquation(gl::FUNC_ADD);
            gl::PixelStorei(gl::UNPACK_ALIGNMENT, 1);
            gl::PixelStorei(gl::UNPACK_ROW_LENGTH, 0)
        }
        let world = world(s).filter(|l| on(l, "visible") && n(l, "opacity", 1.) > 0.);
        if let (Some(m), Some(l)) = (&mut self.model, world) {
            let t = t * n(l, "speed", 1.) as f64;
            if let Some(sim) = &mut self.sim {
                sim.draw(g, m, l, t, &self.wind, src)?
            } else {
                if t < (self.steps as f64) * 0.25 {
                    self.steps = 0;
                    self.distance = 0.
                }
                while (self.steps as f64 + 1.) * 0.25 <= t {
                    self.distance +=
                        self.wind.velocity((self.steps as f64 + 0.5) * 0.25) as f64 * 0.25;
                    self.steps += 1
                }
                let travel =
                    self.distance + self.wind.velocity(t) as f64 * (t - self.steps as f64 * 0.25);
                environment(
                    g,
                    m,
                    l,
                    t as f32,
                    &self.wind,
                    travel as f32,
                    (src, self.mirror.unwrap()),
                )?;
            }
            let graded = if let Some(sim) = &self.sim {
                sim.bloom(g, src, out)?
            } else {
                false
            };
            if !graded {
                out.begin(g.empty);
                let u = program!(g, "screen.vert", "final.frag");
                bind(0, src.tex);
                u.i("scene", 0);
                u.b("projected", m.rig.is_some());
                u.b("bloom", on(l, "lights"));
                u.v("stepUV", &[1. / src.w as f32, 1. / src.h as f32]);
                screen();
            }
        }
        let camera_h = self.sim.as_ref().map_or(out.h, |sim| sim.camera_h);
        let out = self.layers.compose(g, s, out, t, &self.wind, camera_h)?;
        unsafe {
            gl::Disable(gl::BLEND);
            gl::BindFramebuffer(gl::FRAMEBUFFER, 0);
            gl::BindVertexArray(0);
            gl::UseProgram(0)
        }
        Ok(out)
    }
}
fn environment(
    g: &mut Gpu,
    m: &mut Model,
    l: &V,
    t: f32,
    wind: &Wind,
    travel: f32,
    (src, reflection): (Target, Target),
) -> Result<()> {
    let modes = m.pose(t, l);
    let aspect = src.w as f32 / src.h as f32;
    let mut view;
    let span;
    let zoom = n(l, "zoom", 1.);
    if let Some(cam) = m.camera.filter(|_| on(l, "camera")) {
        view = View::new(m.nodes[&cam].transform, (m.fov * 0.5).tan() / zoom, aspect);
        span = view.eye.distance(m.center).max(0.001)
    } else {
        span = m.radius * 2.85 / aspect.min(1.);
        view = View::new(
            Mat4::from_rotation_x(-0.19739556),
            (0.385f32).tan() / zoom,
            aspect,
        );
        view.eye = m.center + view.back * span
    }
    let mut yaw = n(l, "yaw", 0.).to_radians();
    let mut pitch = n(l, "pitch", 0.).to_radians();
    if on(l, "drift") {
        yaw += 0.015 * (t * 0.173).sin() + 0.005 * (t * 0.313).sin();
        pitch += 0.006 * (t * 0.23).cos()
    }
    let pivot = view.eye - view.back * span;
    let rot = |a: Vec3, b: Vec3, r: f32| (a * r.cos() - b * r.sin(), a * r.sin() + b * r.cos());
    (view.right, view.back) = rot(view.right, view.back, yaw);
    (view.up, view.back) = rot(view.up, view.back, pitch);
    view.eye = pivot + view.back * span;
    let theta = n(l, "sun", -8.4).to_radians();
    let sun = Vec3::new(theta.sin(), n(l, "elevation", 0.155), -theta.cos()).normalize();
    let level = m
        .order
        .iter()
        .find(|i| modes[*i] == "water")
        .map(|i| m.nodes[i].transform.w_axis.y);
    let flip = Vec3::new(1., -1., 1.);
    let mirror = View {
        eye: view.eye * flip + Vec3::Y * 2. * level.unwrap_or(0.),
        right: view.right * flip,
        up: view.up * flip,
        back: view.back * flip,
        lens: view.lens,
    };
    let common = |u: &Shader, v: &View| {
        v.set(u, span, [0.; 2]);
        u.v("sun", &sun.to_array());
        u.f("t", t);
        u.f("span", span);
        u.b("rain", on(l, "rain"));
        u.f(
            "bend",
            if on(l, "wind") {
                wind.velocity(t as _)
            } else {
                0.
            },
        );
        u.f("advection", if on(l, "wind") { travel } else { 0. })
    };
    for (cam, target, reflect) in [(&mirror, reflection, true), (&view, src, false)] {
        if reflect && level.is_none() {
            continue;
        }
        target.begin(g.empty);
        unsafe {
            gl::Enable(gl::DEPTH_TEST);
            gl::VertexAttrib4f(3, 1., 1., 1., 1.)
        }
        let u = program!(g, "mesh.vert", "mesh.frag");
        common(u, cam);
        u.i("albedo", 0);
        u.i("reflected", 1);
        u.b("mirror", reflect);
        u.b("waves", on(l, "water"));
        u.f("level", level.unwrap_or(0.));
        u.mat("reflectedVP", mirror.vp(span, [0.; 2]));
        u.b("fog", on(l, "fog"));
        u.b("lamps", on(l, "lights"));
        let mut j = 0;
        if on(l, "lights") {
            for &i in &m.order {
                let node = &m.nodes[&i];
                if let Some((power, color)) = node.light {
                    if modes[&i] == "hidden" || j >= 8 {
                        continue;
                    }
                    let flicker = 0.94
                        + 0.044 * (t * 4.6 + i as f32).sin()
                        + 0.023 * (t * 7.65 + i as f32 * 2.).sin();
                    u.v(
                        &format!("bulbs[{j}]"),
                        &node
                            .transform
                            .w_axis
                            .truncate()
                            .extend(power * flicker)
                            .to_array(),
                    );
                    u.v(&format!("tones[{j}]"), &color);
                    j += 1;
                }
            }
        }
        u.i("numLights", j);
        u.f(
            "shine",
            0.98 + 0.045 * (3.41 * t).sin() + 0.016 * (8.2 * t).cos(),
        );
        bind(
            1,
            if reflect || level.is_none() {
                0
            } else {
                reflection.tex
            },
        );
        for i in &m.order {
            let node = &m.nodes[i];
            let mode = &modes[i];
            let Some(mesh) = node.mesh else { continue };
            if mode == "hidden" || reflect && mode == "water" {
                continue;
            }
            let mat = node.transform;
            u.mat("model", mat);
            u.b("wet", mode == "water");
            u.b("lamp", mode == "light");
            let flex = mode == "wind" && on(l, "wind");
            u.b("foliage", flex);
            if flex {
                let (lo, hi) = m.bounds[mesh];
                let y = mat.row(1).truncate();
                u.f("bottom", mat.w_axis.y + (y * lo).min(y * hi).element_sum());
                u.f("tall", (y * (hi - lo)).abs().element_sum())
            }
            for part in &m.meshes[mesh] {
                u.v("base", &part.base);
                u.v("emission", &part.emission);
                u.f("rough", part.rough);
                u.f("cutoff", part.cutoff);
                u.b("textured", part.tex != 0);
                bind(0, part.tex);
                part.draw()
            }
        }
        // Shade the sky only where the opaque meshes left clear depth. This
        // also avoids marching clouds behind geometry in the reflection pass.
        let u = program!(g, "screen.vert", "sky.frag");
        common(u, cam);
        u.b("clouds", on(l, "clouds"));
        unsafe {
            gl::BindVertexArray(g.empty);
            gl::DepthRange(1., 1.);
            gl::DepthFunc(gl::EQUAL);
            screen();
            gl::DepthFunc(gl::LESS);
            gl::DepthRange(0., 1.);
        }
    }
    if on(l, "rain") || on(l, "fireflies") {
        let empty = g.empty;
        let u = program!(g, "particle.vert", "particle.frag");
        common(u, &view);
        u.f("seed", wind.simulation_seed() as _);
        unsafe {
            gl::Enable(gl::BLEND);
            gl::BlendFunc(gl::SRC_ALPHA, 1);
            gl::DepthMask(0);
            gl::BindVertexArray(empty);
            for (k, c) in [("rain", 4200.), ("fireflies", 175.)] {
                if on(l, k) {
                    u.b("rain", k == "rain");
                    gl::DrawArrays(
                        gl::TRIANGLES,
                        0,
                        6 * (c * n(l, "density", 1.)).round() as i32,
                    )
                }
            }
            gl::DepthMask(1)
        }
    }
    Ok(())
}
