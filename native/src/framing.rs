// Scene and screen rectangles use top-left coordinates. The GPU presenter
// flips the vertical axis once when it writes the Windows back buffer.
use crate::library;
use serde_json::Value;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Framing {
    pub fill: bool,
    pub zoom: u32,
}
impl Default for Framing {
    fn default() -> Self {
        Self {
            fill: false,
            zoom: 100,
        }
    }
}

#[derive(Debug, PartialEq)]
pub struct Placement {
    pub source: [i32; 4],
    pub destination: [i32; 4],
}

impl Framing {
    #[cfg(windows)]
    pub fn from_settings(value: &Value) -> Self {
        Self {
            fill: value["fill"].as_bool().unwrap_or(false),
            zoom: value["zoom"].as_u64().unwrap_or(100).clamp(50, 150) as u32,
        }
    }
    // Allocate enough pixels for the chosen mode. Zoom only affects presentation,
    // so adjusting it doesn't rebuild the simulation or increase GPU memory.
    pub fn dimensions(self, s: &Value, (w, h): (i32, i32)) -> (i32, i32) {
        let default = if s["background"]["image"].is_string() {
            16. / 9.
        } else {
            w as f32 / h as f32
        };
        let aspect = library::n(s, "aspect", default);
        let height = if self.fill {
            (h as f32).max(w as f32 / aspect)
        } else {
            (h as f32).min(w as f32 / aspect)
        };
        let width = height * aspect;
        let (side, pixels) = if library::world(s).is_some() {
            (2560., 3686400.)
        } else {
            (8192., 16588800.)
        };
        let scale = (side / width.max(height))
            .min((pixels / (width * height)).sqrt())
            .min(1.);
        (
            (width * scale).round().max(2.) as _,
            (height * scale).round().max(2.) as _,
        )
    }
    // Limit only the animated desktop, keeping the aspect and the placement
    // calculation independent of the internal framebuffer size.
    pub fn render_size(self, s: &Value, screen: (i32, i32), low_impact: bool) -> (i32, i32) {
        let (w, h) = self.dimensions(s, screen);
        if !low_impact || !library::moving(s) || w * h <= 1920 * 1080 {
            return (w, h);
        }
        let scale = (1920. * 1080. / (w * h) as f64).sqrt();
        (
            (w as f64 * scale).round().max(2.) as _,
            (h as f64 * scale).round().max(2.) as _,
        )
    }
    // Allow a taller sky for projections with a live cloud volume. The
    // calibrated camera spans the same width and stays anchored to the ground.
    pub fn sky_size(
        self,
        camera: (i32, i32),
        screen: (i32, i32),
        low_impact: bool,
    ) -> (i32, i32, i32) {
        let (w, h) = camera;
        let height = w as f64 * screen.1 as f64 / screen.0 as f64;
        if self.fill || height < h as f64 + 1. || height > h as f64 * 1.4 {
            return (w, h, h);
        }
        let budget = if low_impact { 1920. * 1080. } else { 3686400. };
        let scale = (budget / (height * w as f64)).sqrt().min(1.);
        let width = (w as f64 * scale).round().max(2.) as i32;
        let total = (height * scale).round().max(2.) as i32;
        let camera_height = (h as f64 * scale).round().max(2.) as i32;
        (width, total, camera_height)
    }
    pub fn placement(self, (sw, sh): (i32, i32), (w, h): (i32, i32)) -> Placement {
        let sx = w as f64 / sw as f64;
        let sy = h as f64 / sh as f64;
        let ratio = if self.fill { sx.max(sy) } else { sx.min(sy) } * (self.zoom as f64 / 100.);
        let axis = |src: i32, dst: i32| {
            let take = ((dst as f64 / ratio).round() as i32).clamp(1, src);
            let draw = ((src as f64 * ratio).round() as i32).clamp(1, dst);
            ((src - take) / 2, take, (dst - draw) / 2, draw)
        };
        let (x, cw, dx, dw) = axis(sw, w);
        let (y, ch, dy, dh) = axis(sh, h);
        Placement {
            source: [x, y, cw, ch],
            destination: [dx, dy, dw, dh],
        }
    }
}
impl Placement {
    pub fn compose(&self, image: image::RgbaImage, (w, h): (i32, i32)) -> image::RgbaImage {
        let [x, y, cw, ch] = self.source;
        let [dx, dy, dw, dh] = self.destination;
        let img = if (cw, ch) == (dw, dh) && image.dimensions() == (dw as _, dh as _) {
            image
        } else {
            let src = image::imageops::crop_imm(&image, x as _, y as _, cw as _, ch as _);
            image::imageops::resize(
                &*src,
                dw as _,
                dh as _,
                image::imageops::FilterType::Triangle,
            )
        };
        if (dw, dh) == (w, h) {
            return img;
        }
        let mut canvas = image::RgbaImage::from_pixel(w as _, h as _, image::Rgba([0, 0, 0, 255]));
        image::imageops::replace(&mut canvas, &img, dx as _, dy as _);
        canvas
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn world_scene() -> Value {
        serde_json::json!({"aspect":16./9., "layers":[{"type":"world"}]})
    }
    #[test]
    fn playback_budget_preserves_framing_stills_and_exports() {
        let fit = Framing::default();
        let mut scene = library::START["last-train"].clone();
        let screen = (3840, 2160);
        assert_eq!(fit.render_size(&scene, screen, true), (1920, 1080));
        assert_eq!(fit.render_size(&scene, screen, false), screen);
        assert_eq!(fit.render_size(&scene, (1280, 720), true), (1280, 720));
        let fill = Framing {
            fill: true,
            zoom: 100,
        };
        assert_eq!(fill.render_size(&scene, (2560, 1600), true), (1920, 1080));
        scene["layers"][0]["speed"] = 0.into();
        assert_eq!(fit.render_size(&scene, screen, true), screen);
    }
    #[test]
    fn extend_sky_without_cropping_or_zooming() {
        let fit = Framing::default();
        let camera = (1920, 1080);
        let (w, h, ch) = fit.sky_size(camera, (1920, 1200), true);
        assert!(w * h <= 1920 * 1080 + 1920 && ch < h);
        assert!((w as f32 / ch as f32 - 16. / 9.).abs() < 0.002);
        assert_eq!(
            fit.sky_size(camera, (1920, 1200), false),
            (1920, 1200, 1080)
        );
        assert_eq!(
            fit.sky_size(camera, (1920, 1080), false),
            (1920, 1080, 1080)
        );
        assert_eq!(
            fit.sky_size(camera, (2560, 1080), false),
            (1920, 1080, 1080)
        );
        assert_eq!(
            fit.sky_size(camera, (1080, 1920), false),
            (1920, 1080, 1080)
        );
        assert_eq!(
            Framing {
                fill: true,
                zoom: 100
            }
            .sky_size(camera, (1920, 1200), false),
            (1920, 1080, 1080)
        );
        let (w, h, ch) = fit.sky_size((2560, 1440), (2560, 1600), false);
        assert!(w * h <= 3686400 + 2560 && ch < h);
        assert!((w as f32 / ch as f32 - 16. / 9.).abs() < 0.002);
    }
    #[test]
    fn fit_preserves_edges_and_centers() {
        let fit = Framing::default();
        let s = &world_scene();
        for (screen, rendered) in [
            ((1600, 1050), (1600, 900)),
            ((3840, 2160), (2560, 1440)),
            ((1080, 1920), (1080, 608)),
            ((3440, 1440), (2560, 1440)),
            ((1920, 1080), (1920, 1080)),
            ((1366, 768), (1365, 768)),
        ] {
            assert_eq!(fit.dimensions(s, screen), rendered);
            let p = fit.placement(rendered, screen);
            assert_eq!(p.source, [0, 0, rendered.0, rendered.1]);
            let [x, y, w, h] = p.destination;
            assert!((screen.0 - w - 2 * x).abs() <= 1 && (screen.1 - h - 2 * y).abs() <= 1);
            assert!(w == screen.0 || h == screen.1);
        }
        assert_eq!(
            fit.placement((1600, 900), (1600, 1050)).destination,
            [0, 75, 1600, 900]
        );
    }
    #[test]
    fn fill_and_zoom_crop_only_by_choice() {
        let fill = Framing {
            fill: true,
            zoom: 100,
        };
        assert_eq!(fill.dimensions(&world_scene(), (1200, 900)), (1600, 900));
        let p = fill.placement((1600, 900), (1200, 900));
        assert_eq!(p.source, [200, 0, 1200, 900]);
        assert_eq!(p.destination, [0, 0, 1200, 900]);
        let p = Framing {
            fill: false,
            zoom: 80,
        }
        .placement((1920, 1080), (1920, 1080));
        assert_eq!(p.destination, [192, 108, 1536, 864]);
        let p = Framing {
            fill: false,
            zoom: 125,
        }
        .placement((1920, 1080), (1920, 1080));
        assert_eq!(p.source, [192, 108, 1536, 864]);
    }
    #[test]
    fn cpu_fit_keeps_all_four_corners() {
        let src =
            image::RgbaImage::from_fn(16, 9, |x, y| image::Rgba([x as u8, y as u8, 255, 255]));
        let dst = Framing::default()
            .placement((16, 9), (16, 13))
            .compose(src.clone(), (16, 13));
        for (x, y) in [(0, 0), (0, 8), (15, 0), (15, 8)] {
            assert_eq!(dst[(x, y + 2)], src[(x, y)]);
        }
        assert_eq!(dst[(8, 1)], image::Rgba([0, 0, 0, 255]));
    }
}
