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
    pub work_alongside: bool,
    /// Private mode: the agent sees and uses only `private_app`.
    pub private_mode: bool,
    /// The app Private mode shares, as computer-use names it; none until the person picks one.
    pub private_app: Option<String>,
    pub mcp_enabled: bool,
    /// Only the shortcuts a person changed; the rest come from the platform defaults.
    pub shortcuts: BTreeMap<String, String>,
    /// Draw each button's shortcut on it in the overlay.
    pub show_shortcut_hints: bool,
    /// Ask GitHub once a day whether a newer release exists.
    pub check_updates: bool,
    /// The codex executable the Codex CLI provider runs; none finds it by itself (PATH, then the Codex app).
    pub codex_path: Option<String>,
    /// The language the bar's microphone listens for ("id", "en-US"); none follows the system's.
    pub dictation_language: Option<String>,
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
            work_alongside: false,
            private_mode: false,
            private_app: None,
            mcp_enabled: false,
            shortcuts: BTreeMap::new(),
            show_shortcut_hints: true,
            check_updates: true,
            codex_path: None,
            dictation_language: None,
        }
    }
}

impl Settings {
    /// The one app the agent may see, while Private mode is on; empty when none is picked, which shares nothing.
    pub fn shared_app(&self) -> Option<&str> {
        self.private_mode.then(|| self.private_app.as_deref().unwrap_or(""))
    }

    /// Whether going to `after` needs a new bridge, which reads these settings only when it starts.
    pub fn restarts_bridge(&self, after: &Settings) -> bool {
        self.model != after.model
            || self.confirm_risky != after.confirm_risky
            || self.confirm_all != after.confirm_all
            || self.pause_on_input != after.pause_on_input
            || self.work_alongside != after.work_alongside
            || self.shared_app() != after.shared_app()
            || self.codex_path() != after.codex_path()
    }

    /// The codex executable the person named, trimmed; none when the field is empty.
    pub fn codex_path(&self) -> Option<&str> {
        self.codex_path.as_deref().map(str::trim).filter(|path| !path.is_empty())
    }
}

impl SettingsStore for FileStore {
    fn load(&self) -> Settings {
        let mut settings: Settings = fs::read_to_string(&self.path)
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default();
        settings.shortcuts.remove("history");
        settings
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
        assert!(settings.mic_on && settings.confirm_risky);
        assert!(!settings.mcp_enabled && !settings.private_mode);
        assert!(!settings.confirm_all);
        assert_eq!(settings.default_view, View::Pill);
        assert!(settings.pause_on_input);
        assert!(!settings.work_alongside);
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
    fn a_file_from_before_codex_loads_with_no_codex_path_and_a_named_one_is_kept_trimmed() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        fs::write(&store.path, r#"{"model": {"provider": "codex", "model": "default"}}"#).unwrap();
        let loaded = store.load();
        assert_eq!((loaded.model.provider.as_str(), loaded.codex_path()), ("codex", None));
        let named = Settings { codex_path: Some("  C:\\Tools\\codex.exe ".into()), ..loaded.clone() };
        store.save(&named).unwrap();
        assert_eq!(store.load().codex_path(), Some("C:\\Tools\\codex.exe"));
        assert_eq!(serde_json::to_value(&named).unwrap()["codexPath"], "  C:\\Tools\\codex.exe ");
        let blank = Settings { codex_path: Some("   ".into()), ..loaded.clone() };
        assert_eq!(blank.codex_path(), None);
    }

    #[test]
    fn the_dictation_language_is_none_in_an_older_file_and_kept_when_named() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        fs::write(&store.path, r#"{"appearance":"pill"}"#).unwrap();
        assert_eq!(store.load().dictation_language, None);
        let named = Settings { dictation_language: Some("id".into()), ..Settings::default() };
        store.save(&named).unwrap();
        assert_eq!(store.load().dictation_language.as_deref(), Some("id"));
        assert_eq!(serde_json::to_value(&named).unwrap()["dictationLanguage"], "id");
    }

    #[test]
    fn a_new_codex_path_restarts_the_bridge_and_a_blank_one_is_no_change() {
        let before = Settings::default();
        let named = Settings { codex_path: Some("C:\\Tools\\codex.exe".into()), ..Settings::default() };
        let blank = Settings { codex_path: Some(" ".into()), ..Settings::default() };
        assert!(before.restarts_bridge(&named));
        assert!(!before.restarts_bridge(&blank));
    }

    #[test]
    fn old_history_settings_are_ignored_without_losing_other_preferences() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        let old = r#"{"keepHistory":true,"micOn":false,"shortcuts":{"history":"Ctrl+H","pause":"Ctrl+K"}}"#;
        fs::write(&store.path, old).unwrap();
        let settings = store.load();
        assert!(!settings.mic_on);
        assert_eq!(settings.shortcuts, BTreeMap::from([("pause".into(), "Ctrl+K".into())]));
        store.save(&settings).unwrap();
        assert!(!fs::read_to_string(&store.path).unwrap().contains("keepHistory"));
    }

    #[test]
    fn a_private_mode_file_from_before_the_shared_app_loads_into_private_mode_with_no_app_picked() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        let older = r#"{
            "model": {"provider": "openrouter", "model": "anthropic/claude-haiku-5.5"},
            "appearance": "pill", "defaultView": "pill", "micOn": true, "confirmRisky": true,
            "confirmAll": false, "pauseOnInput": true, "privateMode": true, "keepHistory": true,
            "mcpEnabled": false, "shortcuts": {}, "showShortcutHints": true
        }"#;
        fs::write(&store.path, older).unwrap();
        let loaded = store.load();
        assert!(loaded.private_mode);
        assert_eq!(loaded.private_app, None);
        assert_eq!(loaded.shared_app(), Some(""));
    }

    #[test]
    fn only_private_mode_limits_the_agent_to_the_picked_app() {
        let picked = Settings {
            private_app: Some("Mail".into()),
            ..Settings::default()
        };
        assert_eq!(picked.shared_app(), None);
        let private = Settings {
            private_mode: true,
            ..picked
        };
        assert_eq!(private.shared_app(), Some("Mail"));
    }

    #[test]
    fn a_change_the_bridge_reads_at_start_restarts_it_and_others_do_not() {
        let before = Settings::default();
        let changed = [
            Settings {
                confirm_risky: false,
                ..before.clone()
            },
            Settings {
                confirm_all: true,
                ..before.clone()
            },
            Settings {
                work_alongside: true,
                ..before.clone()
            },
            Settings {
                pause_on_input: false,
                ..before.clone()
            },
            Settings {
                private_mode: true,
                ..before.clone()
            },
            Settings {
                model: ModelRef {
                    provider: "ollama".into(),
                    model: "qwen3-vl".into(),
                },
                ..before.clone()
            },
        ];
        for after in &changed {
            assert!(before.restarts_bridge(after), "{after:?}");
        }
        let unpicked = Settings {
            private_mode: true,
            ..before.clone()
        };
        let picked = Settings {
            private_app: Some("Mail".into()),
            ..unpicked.clone()
        };
        assert!(unpicked.restarts_bridge(&picked));
        let unread = [
            Settings {
                appearance: Appearance::Mascot,
                ..before.clone()
            },
            Settings {
                private_app: Some("Mail".into()),
                ..before.clone()
            },
        ];
        for after in &unread {
            assert!(!before.restarts_bridge(after), "{after:?}");
        }
    }

    #[test]
    fn the_picked_app_is_saved_and_loaded_back() {
        let (_dir, store) = store();
        let settings = Settings {
            private_mode: true,
            private_app: Some("Mail".into()),
            ..Settings::default()
        };
        store.save(&settings).unwrap();
        assert_eq!(store.load(), settings);
        let json = serde_json::to_value(Settings::default()).unwrap();
        assert_eq!(json["privateApp"], serde_json::Value::Null);
    }

    #[test]
    fn the_file_never_holds_an_api_key() {
        let (_dir, store) = store();
        store.save(&Settings::default()).unwrap();
        let text = fs::read_to_string(&store.path).unwrap().to_lowercase();
        assert!(!text.contains("key"), "{text}");
    }
}
