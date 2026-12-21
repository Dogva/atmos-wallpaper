// Console entry point. Keep one copy of the renderer in the Windows download.
fn main() -> std::io::Result<()> {
    let exe = std::env::current_exe()?.with_file_name("Atmos.exe");
    let status = std::process::Command::new(exe)
        .args(std::env::args_os().skip(1))
        .stdin(std::process::Stdio::inherit())
        .stdout(std::process::Stdio::inherit())
        .stderr(std::process::Stdio::inherit())
        .status()?;
    std::process::exit(status.code().unwrap_or(1))
}
