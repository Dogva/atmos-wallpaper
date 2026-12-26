#![cfg_attr(windows, windows_subsystem = "windows")]
mod commands;
mod context;
mod framing;
mod gpu;
mod layers;
mod library;
mod model;
#[cfg(any(windows, test))]
mod monitor;
#[cfg(any(windows, test))]
mod pacing;
#[cfg(windows)]
mod player;
mod renderer;
#[cfg(any(windows, test))]
mod session;
mod simulation;
#[cfg(any(windows, test))]
mod startup;
#[cfg(windows)]
mod studio;
#[cfg(any(test, windows))]
mod updates;
#[cfg(not(windows))]
mod player {
    pub fn control(action: &str, _: &str, _: Option<i32>) -> anyhow::Result<serde_json::Value> {
        anyhow::ensure!(
            matches!(action, "status" | "refresh"),
            "Desktop playback requires Windows"
        );
        Ok(serde_json::json!({"state":"stopped","id":null,"monitors":[]}))
    }
}
fn main() {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    #[cfg(windows)]
    {
        if args.first().is_some_and(|a| a == "_player") {
            if let Err(e) = player::serve() {
                eprintln!("{e:#}");
                std::process::exit(1)
            }
            return;
        }
        let startup = args.as_slice() == ["--startup"];
        let after_update = args.as_slice() == ["--after-update"];
        if after_update && unsafe { player::focus_editor() != 0 } {
            return;
        }
        let launch = startup || after_update || args.is_empty();
        if launch && player::restore_saved(startup) {
            return;
        }
        if launch || args.len() == 1 && std::path::Path::new(&args[0]).is_file() {
            player::refresh_shortcuts();
            let path = if launch {
                None
            } else {
                args.first().map(Into::into)
            };
            if let Err(e) = studio::run(path) {
                player::error(&format!("{e:#}"))
            }
            return;
        }
    }
    if let Err(e) = commands::cli(&args) {
        eprintln!("{}", serde_json::json!({"error":format!("{e:#}")}));
        std::process::exit(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use library::*;
    use serde_json::json;
    #[test]
    fn defaults_to_sixty_and_respects_low_impact_and_user_limits() {
        assert_eq!(frame_limit(&json!({}), false), 60);
        assert_eq!(frame_limit(&json!({"low_impact":true}), false), 15);
        assert_eq!(frame_limit(&json!({"fps":60, "low_impact":true}), true), 10);
        assert_eq!(frame_limit(&json!({"fps":8}), false), 8);
        assert_eq!(
            frame_limit(&json!({"fps":30, "low_impact":false}), true),
            30
        );
        assert_eq!(frame_limit(&json!({"fps":0}), true), 1);
        assert!(on(&json!({}), "auto_pause"));
        assert!(!on(&json!({"auto_pause":false}), "auto_pause"));
    }
    #[test]
    fn rejects_untrusted_paths_and_scripts() {
        for path in ["../scene", "..", "dir/scene", "x:y", r"C:\file", "a.json"] {
            assert!(scene_path(path).is_err());
        }
        let mut scene = json!({
            "name":"Program", "background":{"colors":["#153548","#041420"]},
            "layers":[{"type":"program","code":include_str!("../../examples/koi-pond.py")}]
        });
        assert!(validate(&scene).is_ok());
        scene["layers"][0]["code"] = json!("print('test')");
        assert!(validate(&scene).is_err());
    }
    #[test]
    fn parameter_bounds() {
        let mut s = START["last-train"].clone();
        assert!(validate(&s).is_ok());
        s["weather"]["wind"] = json!(1.01);
        assert!(validate(&s).is_err());
        s["weather"]["wind"] = json!(0.48);
        s["layers"][0]["type"] = json!("missing");
        assert!(validate(&s).is_err());
        assert_eq!(
            commands::fields("world").unwrap()["humidity"]["default"],
            0.72
        );
    }
    #[test]
    fn seeded_wind() {
        let a = Wind::new(&START["last-train"]);
        let mut s = START["last-train"].clone();
        s["weather"]["seed"] = json!(49);
        assert_ne!(a.velocity(3.), Wind::new(&s).velocity(3.));
        assert_eq!(a.velocity(6.), Wind::new(&START["last-train"]).velocity(6.));
        assert_eq!(a.simulation_seed(), 734 + 172);
    }
    #[test]
    fn wall_clock_does_not_require_animation() {
        let s = &json!({"layers":[{"type":"hills"},{"type":"clock"}]});
        assert!(clock_visible(s));
        assert!(!moving(s));
    }
    #[test]
    fn opaque_world_suppresses_hidden_animation_and_clock_deadlines() {
        let mut s = json!({"layers":[{"type":"rain"},{"type":"clock"},{"type":"world","speed":0}]});
        assert!(!moving(&s) && !clock_visible(&s));
        s["layers"][2]["opacity"] = json!(0.5);
        assert!(moving(&s) && clock_visible(&s));
    }
    #[test]
    fn idle_scene() {
        let mut s = json!({"layers":[{"type":"world"}]});
        assert!(moving(&s));
        s["layers"][0]["label"] = json!("Live simulation");
        for k in EFFECTS {
            s["layers"][0][k] = json!(false)
        }
        assert!(!moving(&s));
        s["layers"][0]["rain"] = json!(true);
        assert!(moving(&s));
        s["layers"][0]["visible"] = json!(false);
        assert!(!moving(&s));
    }
    #[test]
    fn glb_validation_and_motion() {
        let data = include_bytes!("../../tests/fixtures/lantern-lake.glb");
        assert!(model::Model::load(&data[..80], None).is_err());
        let mut m = model::Model::load(data, None).unwrap();
        assert!(m.camera.is_some());
        let modes = m.pose(3., &json!({}));
        assert!(modes.values().any(|k| k == "water"));
        let modes = m.pose(4., &json!({"objects":{"0":"hidden"}}));
        assert_eq!(modes[&0], "hidden");
    }
}
