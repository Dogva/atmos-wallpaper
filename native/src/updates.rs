// Only the editor checks GitHub. A cached version is a hint for the UI,
// never a source for a download URL, checksum or installation command.
use anyhow::{ensure, Context, Result};
use semver::Version;
use serde_json::Value;
use sha2::{Digest, Sha256};

const CURRENT: &str = env!("CARGO_PKG_VERSION");
const MAX_BYTES: u64 = 128 * 1024 * 1024;

fn stable(version: &str) -> Result<Version> {
    let v = Version::parse(version)?;
    ensure!(
        v.pre.is_empty() && v.build.is_empty(),
        "Expected a stable release"
    );
    Ok(v)
}

fn newer(release: &Value) -> Result<Option<Version>> {
    ensure!(
        release["draft"] == false && release["prerelease"] == false,
        "Unpublished release"
    );
    let tag = release["tag_name"]
        .as_str()
        .and_then(|s| s.strip_prefix('v'))
        .context("Invalid release tag")?;
    let v = stable(tag)?;
    Ok((v > stable(CURRENT)?).then_some(v))
}

fn due(prefs: &Value, now: i64) -> bool {
    let last = prefs["updates_checked"].as_i64().unwrap_or(0);
    prefs["auto_updates"] != false && (last <= 0 || now < last || now.saturating_sub(last) >= 86400)
}

struct Installer {
    name: String,
    size: u64,
    digest: String,
}

impl Installer {
    fn for_release(release: &Value, requested: &Version) -> Result<Self> {
        ensure!(
            newer(release)?.as_ref() == Some(requested),
            "Release changed. Check again."
        );
        let name = format!("Atmos-{requested}-windows-x64.msi");
        let asset = release["assets"]
            .as_array()
            .and_then(|items| items.iter().find(|a| a["name"] == name))
            .context("Windows installer missing. See the release page.")?;
        let size = asset["size"]
            .as_u64()
            .filter(|n| (1..=MAX_BYTES).contains(n))
            .context("Unexpected installer size.")?;
        let digest = asset["digest"]
            .as_str()
            .and_then(|s| s.strip_prefix("sha256:"))
            .filter(|s| s.len() == 64 && s.bytes().all(|c| c.is_ascii_hexdigit()))
            .context("GitHub did not supply a valid checksum.")?
            .to_ascii_lowercase();
        Ok(Self { name, size, digest })
    }

    fn verify(&self, data: &[u8]) -> Result<()> {
        ensure!(
            data.len() as u64 == self.size && format!("{:x}", Sha256::digest(data)) == self.digest,
            "Installer verification failed. Try again."
        );
        Ok(())
    }
}

#[cfg(windows)]
pub mod desktop {
    use super::*;
    use crate::library::{home, prefs, write};
    use std::{path::PathBuf, process::Command, thread, time::Duration};

    pub const RELEASES: &str = "https://github.com/Dogva/atmos-wallpaper/releases/latest";
    const API: &str = "https://api.github.com/repos/Dogva/atmos-wallpaper/releases/latest";

    fn get(url: &str, limit: u64, seconds: u64) -> Result<Vec<u8>> {
        let agent = ureq::Agent::config_builder()
            .user_agent(concat!("Atmos-Wallpaper/", env!("CARGO_PKG_VERSION")))
            .https_only(true)
            .timeout_global(Some(Duration::from_secs(seconds)))
            .build()
            .new_agent();
        let mut response = agent.get(url).call()?;
        ensure!(response.status() == 200, "Unexpected response");
        Ok(response
            .body_mut()
            .with_config()
            .limit(limit)
            .read_to_vec()?)
    }

    enum Outcome {
        Checked(Option<Version>),
        Downloaded(PathBuf),
    }

    fn fetch(request: Option<Version>) -> Result<Outcome> {
        let data =
            get(API, 1024 * 1024, 15).map_err(|err| match err.downcast_ref::<ureq::Error>() {
                Some(ureq::Error::StatusCode(404)) => {
                    anyhow::anyhow!("No published release found.")
                }
                Some(ureq::Error::StatusCode(403 | 429)) => {
                    anyhow::anyhow!("GitHub limited requests. Try again later.")
                }
                _ => anyhow::anyhow!("Could not reach GitHub. Try again later."),
            })?;
        let release: Value = serde_json::from_slice(&data).context("Invalid GitHub response.")?;
        let Some(version) = request else {
            return Ok(Outcome::Checked(newer(&release)?));
        };
        let installer = Installer::for_release(&release, &version)?;
        let url = format!(
            "https://github.com/Dogva/atmos-wallpaper/releases/download/v{version}/{}",
            installer.name
        );
        let data = get(&url, installer.size, 180).context("Download failed. Please retry.")?;
        installer.verify(&data)?;
        let path = home().join("updates").join(installer.name);
        write(&path, &data).context("Could not save the installer.")?;
        Ok(Outcome::Downloaded(path))
    }

    #[derive(Default)]
    pub struct Updates {
        job: Option<thread::JoinHandle<Result<Outcome>>>,
        pub available: Option<Version>,
        pub message: String,
    }

    impl Updates {
        pub fn new(settings: &Value) -> Self {
            let available = settings["update_version"]
                .as_str()
                .and_then(|s| stable(s).ok())
                .filter(|v| v > &stable(CURRENT).unwrap());
            Self {
                available,
                ..Self::default()
            }
        }

        pub fn busy(&self) -> bool {
            self.job.is_some()
        }

        pub fn start(&mut self, install: bool) {
            if self.busy() {
                return;
            }
            let request = if install {
                self.available.clone()
            } else {
                None
            };
            self.message = if request.is_some() {
                "Downloading and verifying…"
            } else {
                "Checking GitHub…"
            }
            .into();
            self.job = Some(thread::spawn(move || fetch(request)));
        }

        // Called from the editor's existing status tick. No network I/O on the UI thread.
        pub fn poll(&mut self, settings: &mut Value, clean: bool) -> bool {
            let now = chrono::Utc::now().timestamp();
            let Some(job) = &self.job else {
                if due(settings, now) {
                    self.start(false)
                }
                return false;
            };
            if !job.is_finished() {
                return false;
            }
            let result = self
                .job
                .take()
                .unwrap()
                .join()
                .unwrap_or_else(|_| Err(anyhow::anyhow!("Update check interrupted.")));
            settings["updates_checked"] = now.into();
            match result {
                Ok(Outcome::Checked(version)) => {
                    self.available = version;
                    settings["update_version"] =
                        self.available.as_ref().map(ToString::to_string).into();
                    self.message = if self.available.is_some() {
                        String::new()
                    } else {
                        "You're up to date.".into()
                    };
                }
                Ok(Outcome::Downloaded(path)) => {
                    if !clean {
                        self.message = "Save your changes, then retry the update.".into();
                    } else if let Err(error) = launch_installer(path) {
                        self.message = error.to_string();
                    } else {
                        return true;
                    }
                }
                Err(error) => self.message = error.to_string(),
            }
            let _ = prefs(settings);
            false
        }
    }

    fn launch_installer(path: PathBuf) -> Result<()> {
        let system =
            std::env::var_os("SystemRoot").context("Windows system directory unavailable.")?;
        let installer = PathBuf::from(system).join("System32/msiexec.exe");
        crate::player::control("quit_for_update", "", None)
            .context("Quit the tray player and retry.")?;
        Command::new(installer)
            .arg("/i")
            .arg(path)
            .arg("ATMOS_REOPEN=1")
            .spawn()
            .context("Could not open Windows Installer.")?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn release() -> Value {
        json!({"tag_name":"v9.10.0", "prerelease":false,"draft":false, "assets":[
            {"name":"Atmos-9.10.0-windows-x64.msi","size":3,
             "digest":format!("sha256:{:x}", Sha256::digest(b"msi"))}
        ]})
    }

    #[test]
    fn stable_tags_only() {
        let mut r = release();
        assert!(newer(&r).unwrap().is_some());
        r["tag_name"] = json!(format!("v{CURRENT}"));
        assert!(newer(&r).unwrap().is_none());
        r["tag_name"] = json!("v0.0.1");
        assert!(newer(&r).unwrap().is_none());
        for tag in ["v9.1.1-rc.1", "v9.1.1+test", "v1/../file", "latest"] {
            r["tag_name"] = json!(tag);
            assert!(newer(&r).is_err());
        }
        for field in ["draft", "prerelease"] {
            let mut r = release();
            r[field] = json!(true);
            assert!(newer(&r).is_err());
        }
    }

    #[test]
    fn checks_are_optional_and_daily() {
        let mut prefs = json!({"updates_checked":100});
        assert!(!due(&prefs, 86499));
        assert!(due(&prefs, 86500));
        prefs["auto_updates"] = json!(false);
        assert!(!due(&prefs, 99999));
    }

    #[test]
    fn only_verified_matching_installers() {
        let v = stable("9.10.0").unwrap();
        let installer = Installer::for_release(&release(), &v).unwrap();
        assert_eq!(installer.name, "Atmos-9.10.0-windows-x64.msi");
        assert!(installer.verify(b"msi").is_ok());
        assert!(installer.verify(b"exe").is_err());
        assert!(installer.verify(b"ms").is_err());
        assert!(Installer::for_release(&release(), &stable("9.10.1").unwrap()).is_err());
        for field in ["name", "size", "digest"] {
            let mut r = release();
            r["assets"][0][field] = Value::Null;
            assert!(Installer::for_release(&r, &v).is_err());
        }
    }
}
