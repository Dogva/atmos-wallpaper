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
    // This map is the source of truth even while a monitor has no window.
    // A disconnect, a renderer failure or a changed layout never edits it.
    pub fn assignment(&self, screen: &str) -> Option<(&str, bool)> {
        match self.displays.get(screen) {
            Some((id, paused)) => (!id.is_empty()).then_some((id.as_str(), *paused)),
            None => self.default.as_deref().map(|id| (id, false)),
        }
    }

    pub fn set_all(&mut self, scene: Option<&str>) {
        self.default = scene.map(str::to_owned);
        self.displays.clear();
    }

    pub fn limit_to_saved(&mut self, connected: impl Iterator<Item = String>) {
        if let Some(scene) = self.default.take() {
            for key in connected {
                self.displays
                    .entry(key)
                    .or_insert_with(|| (scene.clone(), false));
            }
            self.displays.retain(|_, (id, _)| !id.is_empty());
        }
    }

    pub fn set_screen(&mut self, screen: &str, scene: Option<&str>) {
        if scene.is_none() && self.default.is_none() {
            self.displays.remove(screen);
        } else {
            self.displays
                .insert(screen.into(), (scene.unwrap_or_default().into(), false));
        }
    }

    pub fn set_paused(&mut self, screen: &str, paused: bool) {
        if let Some((id, _)) = self.assignment(screen) {
            self.displays.insert(screen.into(), (id.into(), paused));
        }
    }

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
    fn targeted_changes_keep_default_and_stopped_displays_after_restart() {
        let mut session = Session::default();
        session.set_all(Some("last-train"));
        session.set_screen("laptop", None);
        session.set_paused("left", true);
        let mut session: Session =
            serde_json::from_slice(&serde_json::to_vec(&session).unwrap()).unwrap();
        session.set_screen("right", Some("far-side"));
        session.set_paused("laptop", false);
        assert_eq!(session.assignment("laptop"), None);
        assert_eq!(session.assignment("left"), Some(("last-train", true)));
        assert_eq!(session.assignment("right"), Some(("far-side", false)));
        assert_eq!(session.assignment("new"), Some(("last-train", false)));
        session.limit_to_saved(["new", "laptop", "left"].map(String::from).into_iter());
        assert_eq!(session.assignment("laptop"), None);
        assert_eq!(session.assignment("left"), Some(("last-train", true)));
        assert_eq!(session.assignment("right"), Some(("far-side", false)));
        assert_eq!(session.assignment("new"), Some(("last-train", false)));
        assert_eq!(session.assignment("office"), None);
        session.set_all(None);
        assert!(!session.active());
        assert!(session.displays.is_empty());
    }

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
