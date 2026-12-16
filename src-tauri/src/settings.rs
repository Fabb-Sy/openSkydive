//! What a person has chosen. Stored as one JSON file; a file that cannot be read means defaults.

use std::collections::BTreeMap;
use std::fs;
use std::io;
use std::path::PathBuf;

use serde::{Deserialize, Serialize};

use crate::model_ref::ModelRef;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum Appearance {
    #[default]
    Pill,
    Popover,
    Mascot,
}

/// Where a task goes once it is sent: the steady pill, or the full panel.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "lowercase")]
pub enum View {
    #[default]
    Pill,
    Panel,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
pub struct Settings {
    pub model: ModelRef,
    pub appearance: Appearance,
    pub default_view: View,
    pub mic_on: bool,
    pub confirm_risky: bool,
    /// Ask before every step that clicks or types, not only the ones that look risky.
    pub confirm_all: bool,
    /// Pause before a click or keystroke when you have just used the mouse or keyboard.
    pub pause_on_input: bool,
    pub private_mode: bool,
    pub keep_history: bool,
    pub mcp_enabled: bool,
    /// Only the shortcuts a person changed; the rest come from the platform defaults.
    pub shortcuts: BTreeMap<String, String>,
    /// Draw each button's shortcut on it in the overlay.
    pub show_shortcut_hints: bool,
    /// Ask GitHub once a day whether a newer release exists.
    pub check_updates: bool,
}

pub trait SettingsStore: Send + Sync {
    fn load(&self) -> Settings;
    fn save(&self, settings: &Settings) -> io::Result<()>;
}

pub struct FileStore {
    path: PathBuf,
}

impl FileStore {
    pub fn new(path: PathBuf) -> Self {
        Self { path }
    }
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            model: ModelRef {
                provider: "openrouter".into(),
                model: "anthropic/claude-haiku-5.5".into(),
            },
            appearance: Appearance::default(),
            default_view: View::default(),
            mic_on: true,
            confirm_risky: true,
            confirm_all: false,
            pause_on_input: true,
            private_mode: false,
            keep_history: true,
            mcp_enabled: false,
            shortcuts: BTreeMap::new(),
            show_shortcut_hints: true,
            check_updates: true,
        }
    }
}

impl SettingsStore for FileStore {
    fn load(&self) -> Settings {
        fs::read_to_string(&self.path)
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default()
    }

    fn save(&self, settings: &Settings) -> io::Result<()> {
        if let Some(dir) = self.path.parent() {
            fs::create_dir_all(dir)?;
        }
        fs::write(&self.path, serde_json::to_string_pretty(settings)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn store() -> (tempfile::TempDir, FileStore) {
        let dir = tempfile::tempdir().unwrap();
        let store = FileStore::new(dir.path().join("nested").join("settings.json"));
        (dir, store)
    }

    #[test]
    fn defaults_use_haiku_through_openrouter() {
        assert_eq!(
            Settings::default().model.to_string(),
            "openrouter/anthropic/claude-haiku-5.5"
        );
    }

    #[test]
    fn defaults_are_the_top_pill_with_the_mic_on_and_confirmations_on() {
        let settings = Settings::default();
        assert_eq!(settings.appearance, Appearance::Pill);
        assert!(settings.mic_on && settings.confirm_risky && settings.keep_history);
        assert!(!settings.mcp_enabled && !settings.private_mode);
        assert!(!settings.confirm_all);
        assert_eq!(settings.default_view, View::Pill);
        assert!(settings.pause_on_input);
    }

    #[test]
    fn the_panel_can_be_chosen_and_is_stored_in_lowercase() {
        let settings = Settings {
            default_view: View::Panel,
            ..Settings::default()
        };
        let json = serde_json::to_value(&settings).unwrap();
        assert_eq!(json["defaultView"], "panel");
    }

    #[test]
    fn a_missing_file_loads_defaults() {
        let (_dir, store) = store();
        assert_eq!(store.load(), Settings::default());
    }

    #[test]
    fn what_is_saved_is_loaded_back() {
        let (_dir, store) = store();
        let mut settings = Settings {
            appearance: Appearance::Mascot,
            ..Settings::default()
        };
        settings.shortcuts.insert("pause".into(), "Ctrl+Alt+K".into());
        store.save(&settings).unwrap();
        assert_eq!(store.load(), settings);
    }

    #[test]
    fn a_corrupt_file_loads_defaults() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        fs::write(&store.path, "{ not json").unwrap();
        assert_eq!(store.load(), Settings::default());
    }

    #[test]
    fn a_file_from_an_older_version_keeps_what_it_has_and_fills_the_rest() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        fs::write(&store.path, r#"{"appearance":"popover","someRemovedField":1}"#).unwrap();
        let loaded = store.load();
        assert_eq!(loaded.appearance, Appearance::Popover);
        assert_eq!(loaded.model, Settings::default().model);
    }

    #[test]
    fn shortcut_hints_are_shown_unless_switched_off_even_in_an_older_file() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        fs::write(&store.path, r#"{"appearance":"popover"}"#).unwrap();
        assert!(store.load().show_shortcut_hints);
        let json = serde_json::to_value(Settings::default()).unwrap();
        assert_eq!(json["showShortcutHints"], true);
    }

    #[test]
    fn update_checks_are_on_unless_switched_off_even_in_an_older_file() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        fs::write(&store.path, r#"{"appearance":"popover","showShortcutHints":false}"#).unwrap();
        let loaded = store.load();
        assert!(loaded.check_updates);
        assert!(!loaded.show_shortcut_hints);
        let off = Settings {
            check_updates: false,
            ..Settings::default()
        };
        store.save(&off).unwrap();
        assert!(!store.load().check_updates);
        assert_eq!(serde_json::to_value(&off).unwrap()["checkUpdates"], false);
    }

    #[test]
    fn the_file_never_holds_an_api_key() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        let text = fs::read_to_string(&store.path).unwrap().to_lowercase();
        assert!(!text.contains("key"), "{text}");
    }
}
