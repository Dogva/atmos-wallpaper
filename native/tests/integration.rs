#![cfg(not(windows))]
use serde_json::Value;
use std::{path::Path, process::Command};
fn run(home: &Path, args: &[&str]) -> Value {
    let result = Command::new(env!("CARGO_BIN_EXE_atmos"))
        .env("ATMOS_HOME", home)
        .args(args)
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{:?}: {}",
        args,
        String::from_utf8_lossy(&result.stderr)
    );
    serde_json::from_slice(&result.stdout).unwrap()
}
#[test]
fn fresh_library_only_includes_the_three_landscapes() {
    let home = tempfile::tempdir().unwrap();
    let items = run(home.path(), &["list"]);
    let mut ids: Vec<_> = items
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["id"].as_str().unwrap())
        .collect();
    ids.sort_unstable();
    assert_eq!(ids, ["ember-cape", "far-side", "last-train"]);
    assert_eq!(
        run(home.path(), &["images"]),
        serde_json::json!(["beacon.jpg", "orbit.jpg", "platform.jpg"])
    );
}

#[test]
fn saved_model_and_independent_edits() {
    let tmp = tempfile::tempdir().unwrap();
    let p = tmp.path();
    let starters = run(p, &["list"]).as_array().unwrap().len();
    let glb = p.join("New lake.glb");
    std::fs::copy("../tests/fixtures/lantern-lake.glb", &glb).unwrap();
    let import = ["import", glb.to_str().unwrap()];
    let first = run(p, &import);
    assert_eq!(first, run(p, &import));
    let id = first["id"].as_str().unwrap();
    run(p, &["toggle", id, "world.rain", "on"]);
    assert_ne!(first, run(p, &import));
    std::fs::remove_file(glb).unwrap();
    assert_eq!(run(p, &["show", id])["layers"][0]["rain"], true);
    let all = run(p, &["list"]);
    assert_eq!(all.as_array().unwrap().len(), starters + 2);
}

#[test]
fn landscape_switches_preserve_starters_and_stop_when_idle() {
    let home = tempfile::tempdir().unwrap();
    let p = home.path();
    let copy = run(p, &["toggle", "ember-cape", "landscape.water", "off"]);
    let id = copy["id"].as_str().unwrap();
    assert_ne!(id, "ember-cape");
    assert_eq!(run(p, &["show", id])["layers"][0]["water"], false);
    assert!(run(p, &["show", "ember-cape"])["layers"][0]["water"].is_null());
    run(p, &["toggle", id, "clouds", "off"]);
    let items = run(p, &["list"]);
    let item = items
        .as_array()
        .unwrap()
        .iter()
        .find(|i| i["id"] == id)
        .unwrap();
    assert_eq!(item["motion"], "still");
}

#[test]
fn station_clouds_and_mist_are_independent() {
    let home = tempfile::tempdir().unwrap();
    let p = home.path();
    let copy = run(p, &["toggle", "last-train", "landscape.clouds", "off"]);
    let id = copy["id"].as_str().unwrap();
    run(p, &["toggle", id, "landscape.mist", "off"]);
    run(p, &["toggle", id, "landscape.clouds", "on"]);
    let scene = run(p, &["show", id]);
    assert_eq!(scene["layers"][0]["clouds"], true);
    assert_eq!(scene["layers"][0]["mist"], false);
}

#[test]
#[ignore = "Requires an OpenGL 3.3 EGL context"]
fn render_included_scenes() {
    let tmp = tempfile::tempdir().unwrap();
    let p = tmp.path();
    for item in run(p, &["list"]).as_array().unwrap() {
        let name = item["id"].as_str().unwrap();
        // A clock follows wall time. Exclude its pixels across minute boundaries.
        let mut scene = run(p, &["show", name]);
        scene["layers"]
            .as_array_mut()
            .unwrap()
            .retain(|l| l["type"] != "clock");
        let draft = p.join("test.json");
        std::fs::write(&draft, scene.to_string()).unwrap();
        let mut frames = vec![];
        for time in ["2", "8"] {
            let output = p.join("frame.png");
            run(
                p,
                &[
                    "render",
                    draft.to_str().unwrap(),
                    output.to_str().unwrap(),
                    "--time",
                    time,
                    "--width",
                    "480",
                    "--height",
                    "270",
                ],
            );
            let img = image::open(output).unwrap().to_rgb8();
            assert!(img.as_raw().iter().any(|&x| x > 64), "blank {name}");
            frames.push(img);
        }
        assert_eq!(
            frames[0] == frames[1],
            item["motion"] != "animated",
            "{name}"
        );
    }
}

#[test]
#[ignore = "Requires OpenGL and a local v4 projection supplied via ATMOS_TEST_PROJECTION"]
fn gusts_move_palms_without_moving_the_skyline() {
    let Ok(model) = std::env::var("ATMOS_TEST_PROJECTION") else {
        return; // The photographic plate is private and is never bundled.
    };
    let tmp = tempfile::tempdir().unwrap();
    let p = tmp.path();
    let mut scene = run(p, &["model", &model]);
    scene["weather"] = serde_json::json!({"wind":1,"gusts":1,"seed":920});
    // Isolate foliage from rain, changing light and the cloud simulation.
    for effect in [
        "rain",
        "clouds",
        "water",
        "streetlights",
        "lights",
        "fog",
        "exhaust",
        "fireflies",
        "twinkle",
    ] {
        scene["layers"][0][effect] = false.into();
    }
    let draft = p.join("wind.json");
    let output = p.join("frame.png");
    let mut render = |wind: bool, time: &str| {
        scene["layers"][0]["wind"] = wind.into();
        std::fs::write(&draft, scene.to_string()).unwrap();
        run(
            p,
            &[
                "render",
                draft.to_str().unwrap(),
                output.to_str().unwrap(),
                "--width",
                "1920",
                "--height",
                "1200",
                "--time",
                time,
            ],
        );
        image::open(&output).unwrap().to_rgb8()
    };
    let still = render(false, "2");
    for t in ["2", "18"] {
        let gust = render(true, t);
        // The 16:10 fit adds 120 pixels of sky above the 16:9 plate.
        let changed = |x: u32, y: u32, w: u32, h: u32| {
            let crop =
                |img: &image::RgbImage| image::imageops::crop_imm(img, x, y + 120, w, h).to_image();
            crop(&still) != crop(&gust)
        };
        for (x, y, w, h) in [
            (1448, 421, 26, 13),
            (1537, 410, 47, 56),
            (1669, 443, 20, 21),
            (1724, 455, 29, 15),
        ] {
            assert!(!changed(x, y, w, h), "skyline moved at {x},{y} after {t}s");
        }
        assert!(
            changed(1486, 430, 41, 45) && changed(1593, 430, 48, 45),
            "palms still after {t}s"
        );
    }
}
