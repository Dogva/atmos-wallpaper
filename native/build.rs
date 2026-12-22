fn main() {
    println!("cargo:rerun-if-changed=src");
    println!("cargo:rerun-if-changed=atmos.manifest");
    println!("cargo:rerun-if-env-changed=ATMOS_RES");
    if let Ok(res) = std::env::var("ATMOS_RES") {
        println!("cargo:rustc-link-arg={res}");
    }
    let mut cc = cc::Build::new();
    cc.warnings(false);
    cc.file("../packaging/bluehour.c")
        .file("../packaging/atmosphere.c")
        .opt_level(3);
    if std::env::var("CARGO_CFG_TARGET_OS").unwrap() == "windows" {
        // Use the same artwork as the linked Windows icon for the live UI.
        println!("cargo:rerun-if-changed=../assets/atmos.svg");
        let icon = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap()).join("atmos.png");
        let tool = if cfg!(windows) { "magick" } else { "convert" };
        let status = std::process::Command::new(tool)
            .args([
                "-background",
                "none",
                "-density",
                "640",
                "../assets/atmos.svg",
                "-resize",
                "128x128",
                "-strip",
                "-depth",
                "8",
            ])
            .arg(icon)
            .status()
            .expect("ImageMagick is required to build the Windows app icon");
        assert!(status.success(), "Could not rasterize the Atmos app icon");
        cc.file("src/monitor.c")
            .file("src/startup.c")
            .file("../packaging/desktop.c")
            .file("../packaging/tray.c");
    }
    cc.compile("drift_native");
    if std::env::var("CARGO_CFG_TARGET_OS").unwrap() == "windows" {
        for lib in [
            "user32", "gdi32", "shell32", "ole32", "uuid", "opengl32", "setupapi", "advapi32",
            "oleaut32", "dwmapi", "wtsapi32",
        ] {
            println!("cargo:rustc-link-lib={lib}");
        }
    }
    println!("cargo:rerun-if-changed=../packaging");
}
