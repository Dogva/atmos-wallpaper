// Saved separately from Studio preferences so an open editor cannot overwrite
// assignments made by the tray, CLI, or another editor.
#[cfg(windows)]
use crate::library::{home, read, write};
#[cfg(windows)]
use anyhow::Result;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Default, Serialize, Deserialize)]
pub struct Session {
    pub default: Option<String>,
    // Display preference key -> (scene ID, manually paused). An empty ID
    // keeps a stopped display exempt from the all-displays assignment.
    pub displays: HashMap<String, (String, bool)>,
}

impl Session {
    #[cfg(windows)]
    pub fn load() -> Self {
        let mut saved: Self = std::fs::read(home().join("playback.json"))
            .ok()
            .and_then(|data| serde_json::from_slice(&data).ok())
            .unwrap_or_default();
        saved.filter_missing(|id| read(id).is_ok());
        saved
    }

    fn filter_missing(&mut self, valid: impl Fn(&str) -> bool) {
        if self.default.as_deref().is_some_and(|id| !valid(id)) {
            self.default = None;
        }
        for (id, paused) in self.displays.values_mut() {
            if !id.is_empty() && !valid(id) {
                id.clear();
                *paused = false;
            }
        }
    }

    pub fn active(&self) -> bool {
        self.default.is_some() || self.displays.values().any(|(id, _)| !id.is_empty())
    }

    #[cfg(windows)]
    pub fn save(&self) -> Result<()> {
        write(
            &home().join("playback.json"),
            &serde_json::to_vec_pretty(self)?,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restore_independent_screens_pause_and_stop() {
        let original = Session {
            default: Some("last-train".into()),
            displays: HashMap::from([
                ("one".into(), ("ember-cape".into(), true)),
                ("two".into(), (String::new(), false)),
                ("three".into(), ("removed".into(), true)),
            ]),
        };
        let mut restored: Session =
            serde_json::from_slice(&serde_json::to_vec(&original).unwrap()).unwrap();
        restored.filter_missing(|id| id != "removed");
        assert!(restored.active());
        assert_eq!(restored.default, original.default);
        assert_eq!(restored.displays["one"], original.displays["one"]);
        assert_eq!(restored.displays["two"], original.displays["two"]);
        assert_eq!(restored.displays["three"], (String::new(), false));
        restored.filter_missing(|_| false);
        assert!(!restored.active());
        assert!(!Session::default().active());
    }
}
