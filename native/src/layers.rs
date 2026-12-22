use crate::{gpu::*, library::*};
use ab_glyph::{point, Font, FontRef, PxScale, ScaleFont};
use anyhow::{Context, Result};
use serde_json::Value as V;
use std::collections::HashMap;
fn color(v: &V) -> [f32; 3] {
    let x = v
        .as_str()
        .and_then(|s| s.strip_prefix('#'))
        .and_then(|s| u32::from_str_radix(s, 16).ok())
        .unwrap_or(0xffffff);
    [16, 8, 0].map(|i| ((x >> i) & 255) as f32 / 255.)
}
type Tex = (u32, f32, f32);
#[derive(Default)]
pub struct Layers {
    pictures: HashMap<String, Tex>,
    // Whole seconds of signed wind travel, identical to the classic renderer.
    // The fractional part is evaluated at display time, never accumulated per frame.
    wind: Option<Wind>,
    seconds: u32,
    distance: f64,
    labels: HashMap<usize, (String, Tex)>,
    pub composite: Option<Target>,
}
impl Layers {
    fn travel(&mut self, wind: &Wind, time: f64) -> f32 {
        let whole = time.floor() as u32;
        if self.wind.as_ref() != Some(wind) || self.seconds > whole {
            self.wind = Some(*wind);
            self.seconds = 0;
            self.distance = 0.;
        }
        let integral = |start: u32, dt: f64| {
            (0..4)
                .map(|i| {
                    let t = start as f64 + (i as f64 + 0.5) * dt * 0.25;
                    wind.velocity(t) as f64 * dt * 0.25
                })
                .sum::<f64>()
        };
        while self.seconds < whole {
            self.distance += integral(self.seconds, 1.);
            self.seconds += 1;
        }
        (self.distance + integral(whole, time.fract())) as f32
    }

    fn picture(&mut self, g: &mut Gpu, key: &str) -> Result<Tex> {
        if let Some(p) = self.pictures.get(key) {
            return Ok(*p);
        }
        let im = decode(&bytes(&asset(key)?)?)?;
        let (w, h) = im.dimensions();
        let tex = g.texture(w as _, h as _, gl::RGBA8, Some(&im));
        clamp();
        let t = (tex, w as _, h as _);
        self.pictures.insert(key.to_string(), t);
        Ok(t)
    }
    fn label(&mut self, g: &mut Gpu, i: usize, text: String) -> Result<Tex> {
        if let Some((s, p)) = self.labels.get(&i) {
            if *s == text {
                return Ok(*p);
            }
        }
        let font = FontRef::try_from_slice(include_bytes!("../../assets/fonts/Inter.ttf"))?;
        let scale = PxScale::from(144.);
        let f = font.as_scaled(scale);
        let mut x = 0.;
        let mut glyphs = vec![];
        for c in text.chars() {
            let id = f.glyph_id(c);
            let glyph = id.with_scale_and_position(scale, point(x, f.ascent()));
            x += f.h_advance(id);
            if let Some(o) = font.outline_glyph(glyph) {
                glyphs.push(o)
            }
        }
        let w = (x.ceil() as usize).clamp(1, 8192);
        let mut b = vec![255u8; 4 * w * 144];
        for a in b.iter_mut().skip(3).step_by(4) {
            *a = 0
        }
        for glyph in glyphs {
            let p = glyph.px_bounds().min;
            glyph.draw(|x, y, c| {
                let x = x as i32 + p.x as i32;
                let y = y as i32 + p.y as i32;
                if x >= 0 && y >= 0 && x < w as i32 && y < 144 {
                    b[4 * (y as usize * w + x as usize) + 3] = (c * 255.) as _
                }
            })
        }
        let id = if let Some((_, (tex, _, _))) = self.labels.get(&i) {
            bind(0, *tex);
            unsafe {
                gl::TexImage2D(
                    TEX,
                    0,
                    gl::RGBA8 as _,
                    w as _,
                    144,
                    0,
                    gl::RGBA,
                    gl::UNSIGNED_BYTE,
                    b.as_ptr().cast(),
                )
            }
            mip();
            *tex
        } else {
            g.texture(w as _, 144, gl::RGBA8, Some(&b))
        };
        clamp();
        let tex = (id, w as _, 144.);
        self.labels.insert(i, (text, tex));
        Ok(tex)
    }
    pub fn compose(
        &mut self,
        g: &mut Gpu,
        scene: &V,
        out: Target,
        t: f64,
        wind: &Wind,
        camera_h: i32,
    ) -> Result<Target> {
        let world = world(scene).filter(|l| on(l, "visible"));
        if layers(scene).len() == 1 && world.is_some_and(|l| n(l, "opacity", 1.) >= 1.) {
            return Ok(out);
        }
        let dst = if world.is_some() {
            if self.composite.is_none() {
                self.composite = Some(g.target(out.w, out.h, false, false)?)
            }
            self.composite.unwrap()
        } else {
            out
        };
        dst.begin(g.empty);

        let bg = &scene["background"];
        // A fully opaque landscape writes every pixel, including the plate.
        let opaque_landscape = world.is_none()
            && layers(scene).first().is_some_and(|l| {
                l["type"] == "landscape" && on(l, "visible") && n(l, "opacity", 1.) == 1.
            });
        let photo = if let Some(key) = bg["image"].as_str() {
            Some(self.picture(g, key)?)
        } else {
            None
        };
        let a = n(bg, "angle", 90.).to_radians();
        let low = color(&bg["colors"][0]);
        let high = color(
            bg["colors"]
                .as_array()
                .and_then(|c| c.last())
                .unwrap_or(&V::Null),
        );
        let mid = if bg["colors"][2].is_null() {
            std::array::from_fn(|i| (low[i] + high[i]) * 0.5)
        } else {
            color(&bg["colors"][1])
        };
        let vel = wind.velocity(t);
        let travel = t as f32 * n(&scene["weather"], "wind", 0.15) + vel * 0.08;
        for (i, l) in std::iter::once(bg).chain(layers(scene)).enumerate() {
            if (i == 0 && opaque_landscape) || !on(l, "visible") {
                continue;
            }
            let k = l["type"].as_str().unwrap_or("");
            // Localized overlays keep their coordinates in the authored frame.
            let height = if k == "world" || i == 0 {
                dst.h
            } else {
                camera_h
            };
            if camera_h != dst.h {
                unsafe {
                    gl::Viewport(0, dst.h - height, dst.w, height);
                }
            }
            let res = [dst.w as f32, height as f32];
            let ar = res[0] / res[1];
            let default_h = if matches!(k, "aurora" | "meteors") {
                0.4
            } else {
                1.
            };
            let mut span = [n(l, "width", 1.), n(l, "height", default_h)];
            let mut picture = None;
            let particle = [
                "rain",
                "snow",
                "petals",
                "fireflies",
                "stars",
                "glints",
                "birds",
                "trees",
                "program",
                "ripples",
            ]
            .iter()
            .position(|&p| p == k);
            let size = n(
                l,
                "size",
                match k {
                    "orb" => 0.15,
                    "glow" => 0.35,
                    "text" => 0.09,
                    "clock" => 0.16,
                    "trees" | "image" => 0.5,
                    _ => 1.,
                },
            );
            let kind = match k {
                "" | "cutout" => {
                    if let Some((tex, w, h)) = photo {
                        picture = Some(tex);
                        span = [(w / h / ar).max(1.), (ar * h / w).max(1.)]
                    }
                    (k == "cutout") as i32
                }
                "world" => {
                    picture = Some(out.tex);
                    span = [1., 1.];
                    2
                }
                "image" => {
                    let (tex, w, h) =
                        self.picture(g, l["image"].as_str().context("Missing image")?)?;
                    span = [size * w / h / ar, size];
                    picture = Some(tex);
                    2
                }
                "text" | "clock" => {
                    let text = if k == "clock" {
                        chrono::Local::now()
                            .format(match l["format"].as_str() {
                                Some("date") => "%a %d %b",
                                Some("12h") => "%I:%M %p",
                                _ => "%H:%M",
                            })
                            .to_string()
                    } else {
                        l["text"].as_str().unwrap_or("Hello").into()
                    };
                    let (tex, w, h) = self.label(g, i, text)?;
                    span = [size * w / h / ar, size];
                    picture = Some(tex);
                    2
                }
                "glow" => 3,
                "orb" => 4,
                "hills" => 5,
                "waves" => 6,
                "clouds" => 7,
                "tint" => 8,
                "beacon" => 9,
                "aurora" => 10,
                "meteors" => 11,
                _ => particle.unwrap_or(0) as i32,
            };
            if i > 0 && !(i == 1 && opaque_landscape) {
                unsafe {
                    gl::Enable(gl::BLEND);
                    gl::BlendFuncSeparate(
                        gl::SRC_ALPHA,
                        gl::ONE_MINUS_SRC_ALPHA,
                        gl::ONE,
                        gl::ONE_MINUS_SRC_ALPHA,
                    )
                }
            }
            if k == "landscape" {
                let key = l["image"].as_str().context("Missing landscape image")?;
                let (texture, _, _) = self.picture(g, key)?;
                let u = match key {
                    "beacon.jpg" => crate::program!(g, "screen.vert", "cape.frag"),
                    "platform.jpg" => crate::program!(g, "screen.vert", "station.frag"),
                    "orbit.jpg" => crate::program!(g, "screen.vert", "valley.frag"),
                    _ => anyhow::bail!("Unknown landscape image"),
                };
                let time = t * n(l, "speed", 1.) as f64;
                bind(0, texture);
                u.i("photo", 0);
                u.v("res", &res);
                u.f("t", time as f32);
                u.f("wind", wind.velocity(time));
                u.f("travel", self.travel(wind, time));
                u.f("opacity", n(l, "opacity", 1.));
                for &field in landscape_effects(l) {
                    u.b(&format!("show_{field}"), on(l, field));
                }
                screen();
                continue;
            }
            let u = if particle.is_some() {
                g.program(
                    include_str!("particles.vert"),
                    include_str!("particles.frag"),
                )?
            } else {
                g.program(
                    include_str!("../../atmos_app/shaders/screen.vert"),
                    include_str!("layer.frag"),
                )?
            };
            u.v("res", &res);
            u.i("kind", kind);
            u.v("ink", &color(&l["color"]));
            u.v("axis", &[a.cos(), a.sin()]);
            let shadow = if k == "aurora" && l["shadow"].is_null() {
                [149. / 255., 100. / 255., 1.]
            } else {
                color(&l["shadow"])
            };
            u.v(
                "low",
                if matches!(k, "clouds" | "aurora") {
                    &shadow
                } else {
                    &low
                },
            );
            u.v("mid", &mid);
            u.v("high", &high);
            u.f("size", size);
            u.v("span", &span);
            u.v(
                "center",
                &[
                    n(l, "x", 0.5),
                    n(l, "y", if k == "trees" { 1. } else { 0.5 }),
                ],
            );
            u.f("coverage", n(l, "coverage", 0.54));
            u.f(
                "opacity",
                n(
                    l,
                    "opacity",
                    if matches!(k, "glow" | "tint") {
                        0.35
                    } else {
                        1.
                    },
                ),
            );
            u.f("seed", (wind.seed + i as u32 * 29) as _);
            u.f("t", t as f32 * n(l, "speed", 1.));
            u.f("bend", vel * n(l, "flex", 0.8));
            u.f("travel", travel);
            u.f("ground", n(l, "ground", 0.65));
            u.b("splashes", on(l, "splashes"));
            if particle.is_some() {
                unsafe {
                    gl::DrawArrays(
                        gl::TRIANGLES,
                        0,
                        6 * n(
                            l,
                            "count",
                            match k {
                                "program" => 12.,
                                "birds" => 9.,
                                "trees" => 6.,
                                _ => 90.,
                            },
                        ) as i32,
                    )
                }
            } else {
                u.b("mapped", picture.is_some());
                bind(0, picture.unwrap_or(0));
                u.i("picture", 0);
                if let Some(points) = l["points"].as_array() {
                    u.i("count", points.len() as _);
                    for (j, p) in points.iter().enumerate() {
                        u.v(
                            &format!("points[{j}]"),
                            &[
                                p[0].as_f64().unwrap_or(0.) as _,
                                p[1].as_f64().unwrap_or(0.) as _,
                            ],
                        )
                    }
                }
                screen()
            }
        }
        Ok(dst)
    }
}
