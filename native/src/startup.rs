use anyhow::{ensure, Result};
use xml::{escape::escape_str_pcdata, reader::XmlEvent, EventReader};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Startup {
    Off,
    Normal,
    Fast,
}

fn definition(sid: &str, exe: &str) -> String {
    format!(
        include_str!("logon.xml"),
        sid = escape_str_pcdata(sid),
        exe = escape_str_pcdata(exe)
    )
}

// The task name is shared by installations for this user. Only change a task
// we created that still launches this exact copy with the expected arguments.
fn verify_task(text: &str, exe: &str) -> Result<()> {
    // Task Scheduler may include a UTF-16 declaration on a BSTR already decoded here.
    let text = text.trim_start_matches('\u{feff}').trim_start();
    let text = if text.starts_with("<?xml") {
        text.split_once("?>").map_or(text, |(_, body)| body)
    } else {
        text
    };
    let mut path = Vec::new();
    let (mut source, mut command, mut args) = (String::new(), String::new(), String::new());
    let mut actions = 0;
    let mut logon = false;
    for event in EventReader::from_str(text) {
        match event? {
            XmlEvent::StartElement { name, .. } => {
                if path == ["Task", "Actions"] {
                    actions += 1;
                }
                path.push(name.local_name);
                if path == ["Task", "Triggers", "LogonTrigger"] {
                    logon = true;
                }
            }
            XmlEvent::EndElement { .. } => {
                path.pop();
            }
            XmlEvent::Characters(value) | XmlEvent::CData(value) => {
                if path == ["Task", "RegistrationInfo", "Source"] {
                    source.push_str(&value);
                }
                if path == ["Task", "Actions", "Exec", "Command"] {
                    command.push_str(&value);
                }
                if path == ["Task", "Actions", "Exec", "Arguments"] {
                    args.push_str(&value);
                }
            }
            _ => {}
        }
    }
    ensure!(
        logon
            && actions == 1
            && source == "Atmos.Wallpaper"
            && command.eq_ignore_ascii_case(exe)
            && args == "--startup",
        "The startup task belongs to another installation or was edited. It was left unchanged."
    );
    Ok(())
}

// Always install the replacement first. A policy or permission error must
// leave the user's existing sign-in method intact.
fn change(
    old: Startup,
    new: Startup,
    mut set: impl FnMut(Startup, bool) -> Result<()>,
) -> Result<()> {
    if old == new {
        return Ok(());
    }
    if new != Startup::Off {
        set(new, true)?;
    }
    if old != Startup::Off {
        if let Err(error) = set(old, false) {
            if new != Startup::Off {
                if let Err(rollback) = set(new, false) {
                    anyhow::bail!("{error}. Could not undo the new startup entry. {rollback}");
                }
            }
            return Err(error);
        }
    }
    Ok(())
}

#[cfg(windows)]
mod windows {
    use super::*;
    use crate::player::{normal_startup, set_normal_startup, wide};
    use anyhow::Context;
    use std::ptr::{null, null_mut};

    extern "C" {
        fn drift_user_sid(out: *mut u16, capacity: i32) -> i32;
        fn drift_task(
            name: *const u16,
            create: *const u16,
            remove: *const u16,
            found: *mut *mut u16,
        ) -> i32;
    }
    extern "system" {
        fn SysStringLen(s: *const u16) -> u32;
        fn SysFreeString(s: *mut u16);
    }

    struct Task {
        name: Vec<u16>,
        exe: String,
        sid: String,
    }
    impl Task {
        fn new() -> Result<Self> {
            let mut buf = [0; 256];
            let len = unsafe { drift_user_sid(buf.as_mut_ptr(), buf.len() as i32) };
            ensure!(len > 0, "Could not identify the current Windows user.");
            let sid = String::from_utf16(&buf[..len as usize])?;
            let exe = std::env::current_exe()?
                .into_os_string()
                .into_string()
                .map_err(|_| anyhow::anyhow!("Invalid installation path"))?;
            Ok(Self {
                name: wide(format!("Atmos Wallpaper - {sid}")),
                exe,
                sid,
            })
        }
        fn call(&self, create: Option<&str>, remove: Option<&str>) -> Result<Option<String>> {
            let create = create.map(wide);
            let remove = remove.map(wide);
            let mut xml = null_mut();
            let hr = unsafe {
                drift_task(
                    self.name.as_ptr(),
                    create.as_ref().map_or(null(), |v| v.as_ptr()),
                    remove.as_ref().map_or(null(), |v| v.as_ptr()),
                    &mut xml,
                )
            };
            ensure!(
                hr >= 0,
                "Windows Task Scheduler error 0x{hr:08X}. Normal startup is available."
            );
            if xml.is_null() {
                return Ok(None);
            }
            let text = unsafe {
                let value =
                    String::from_utf16(std::slice::from_raw_parts(xml, SysStringLen(xml) as usize));
                SysFreeString(xml);
                value?
            };
            if let Err(err) = verify_task(&text, &self.exe) {
                if create.is_some() {
                    // TASK_CREATE guarantees a new entry. Delete only if the
                    // scheduler still reports the exact snapshot it returned.
                    self.call(None, Some(&text))
                        .context("Could not undo an incomplete registration")?;
                    anyhow::bail!("Task Scheduler did not save the sign-in trigger and command. Normal startup is unchanged.");
                }
                return Err(err);
            }
            Ok(Some(text))
        }
        fn set(&self, enabled: bool) -> Result<()> {
            if enabled {
                self.call(Some(&definition(&self.sid, &self.exe)), None)?
                    .context("Task Scheduler did not return the registered task")?;
            } else if let Some(text) = self.call(None, None)? {
                self.call(None, Some(&text))?;
            }
            Ok(())
        }
    }
    impl Startup {
        pub fn detect() -> (Self, Option<String>) {
            let normal = normal_startup();
            let fallback = if normal { Self::Normal } else { Self::Off };
            match Task::new().and_then(|task| task.call(None, None)) {
                Ok(Some(_)) => (Self::Fast, None),
                Ok(None) => (fallback, None),
                Err(err) => (fallback, Some(err.to_string())),
            }
        }
        pub fn switch(self, new: Self) -> Result<()> {
            change(self, new, |kind, enabled| match kind {
                Self::Normal => set_normal_startup(enabled),
                Self::Fast => Task::new()?
                    .set(enabled)
                    .context("Could not change Fast startup"),
                Self::Off => unreachable!(),
            })
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{Startup::*, *};

    #[test]
    fn per_user_battery_friendly_logon() {
        let path = r"C:\Apps & Tools\漂流\Atmos.exe";
        let xml = definition("S-1-5-21-1000", path);
        assert_eq!(xml.matches("<UserId>S-1-5-21-1000</UserId>").count(), 2);
        for expected in [
            "<LogonTrigger>",
            "<LogonType>InteractiveToken</LogonType>",
            "<RunLevel>LeastPrivilege</RunLevel>",
            "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>",
            "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>",
            "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>",
        ] {
            assert!(xml.contains(expected));
        }
        assert!(!xml.contains("<Delay>"));
        verify_task(&xml, path).unwrap();
        verify_task(
            &format!(r#"<?xml version="1.0" encoding="UTF-16"?>{xml}"#),
            path,
        )
        .unwrap();
        assert!(verify_task(&xml, r"D:\Other\Atmos.exe").is_err());
        assert!(verify_task(&xml.replace("--startup", "--other"), path).is_err());
        assert!(verify_task(&xml.replace("LogonTrigger", "BootTrigger"), path).is_err());
        assert!(verify_task(&xml.replace(path, ""), "other.exe").is_err());
        assert!(verify_task(&xml.replace("</Actions>", "<Exec/></Actions>"), path).is_err());
        assert!(verify_task(&xml.replace("Atmos.Wallpaper", "Other"), path).is_err());
    }

    #[test]
    fn switching_and_disabling_leave_one_or_zero_entries() {
        let mut installed = Vec::new();
        let mut old = Off;
        for new in [Normal, Fast, Normal, Off, Fast, Fast, Off] {
            change(old, new, |mode, add| {
                if add {
                    installed.push(mode);
                } else {
                    installed.retain(|m| *m != mode);
                }
                Ok(())
            })
            .unwrap();
            assert_eq!(installed, if new == Off { vec![] } else { vec![new] });
            old = new;
        }
    }

    #[test]
    fn failed_switch_preserves_previous_method() {
        for failed in [Fast, Normal] {
            let mut installed = vec![Normal];
            let result = change(Normal, Fast, |method, add| {
                ensure!(method != failed, "access denied");
                if add {
                    installed.push(method);
                } else {
                    installed.retain(|m| *m != method);
                }
                Ok(())
            });
            assert!(result.is_err());
            assert_eq!(installed, [Normal]);
        }
    }
}
