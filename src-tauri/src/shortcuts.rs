//! The global shortcuts: one table of defaults per platform, plus what a person changed.

use std::collections::BTreeMap;

pub const ACTIONS: [&str; 10] = [
    "toggle",
    "pause",
    "mic",
    "modeAct",
    "modeDry",
    "modeGuide",
    "allow",
    "skip",
    "rerun",
    "settings",
];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Platform {
    Mac,
    Windows,
    Linux,
}

impl Platform {
    pub fn current() -> Self {
        if cfg!(target_os = "macos") {
            Platform::Mac
        } else if cfg!(target_os = "linux") {
            Platform::Linux
        } else {
            Platform::Windows
        }
    }

    /// The name the overlay uses for this platform.
    pub fn name(self) -> &'static str {
        match self {
            Platform::Mac => "mac",
            Platform::Windows => "windows",
            Platform::Linux => "linux",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Clash {
    pub keys: String,
    pub actions: Vec<String>,
}

pub type Bindings = BTreeMap<String, String>;

/// Each action's key after the platform's modifier. `src/core/shortcuts.ts` keeps a copy for the browser preview.
const PANEL_KEYS: [(&str, &str, &str); 9] = [
    // (action, Mac key, Windows and Linux key)
    ("pause", "P", "P"),
    ("mic", "D", "D"),
    ("modeAct", "1", "1"),
    ("modeDry", "2", "2"),
    ("modeGuide", "3", "3"),
    ("allow", "Enter", "Enter"),
    ("skip", "Backspace", "Backspace"),
    ("rerun", "R", "R"),
    ("settings", ",", ","),
];

pub fn defaults(platform: Platform) -> Bindings {
    // Alt+Space opens the window menu on Windows and in GNOME and KDE; ⌘ on a Mac is Ctrl elsewhere.
    let (toggle, modifier) = match platform {
        Platform::Mac => ("Alt+Space", "Cmd"),
        Platform::Windows | Platform::Linux => ("Ctrl+Shift+Space", "Ctrl"),
    };
    let mut bindings = Bindings::from([("toggle".to_string(), toggle.to_string())]);
    for (action, mac, pc) in PANEL_KEYS {
        let key = if platform == Platform::Mac { mac } else { pc };
        bindings.insert(action.to_string(), format!("{modifier}+{key}"));
    }
    bindings
}

/// The bindings registered with the system; the rest work only while the panel has the keyboard.
pub fn global_bindings(bindings: &Bindings) -> Bindings {
    bindings
        .iter()
        .filter(|(action, _)| *action == "toggle")
        .map(|(a, k)| (a.clone(), k.clone()))
        .collect()
}

/// The defaults with a person's changes on top. Changes for unknown actions are dropped.
pub fn resolve(platform: Platform, changed: &BTreeMap<String, String>) -> Bindings {
    let mut bindings = defaults(platform);
    for (action, keys) in changed {
        if let Some(slot) = bindings.get_mut(action) {
            *slot = keys.clone();
        }
    }
    bindings
}

fn normalize(keys: &str) -> String {
    let mut parts: Vec<String> = keys.split('+').map(|part| part.trim().to_lowercase()).collect();
    let key = parts.pop().unwrap_or_default();
    parts.sort();
    parts.push(key);
    parts.join("+")
}

/// Every set of keys that more than one action is bound to.
pub fn find_clashes(bindings: &Bindings) -> Vec<Clash> {
    let mut by_keys: BTreeMap<String, Clash> = BTreeMap::new();
    for (action, keys) in bindings {
        let clash = by_keys.entry(normalize(keys)).or_insert_with(|| Clash {
            keys: keys.clone(),
            actions: vec![],
        });
        clash.actions.push(action.clone());
    }
    by_keys.into_values().filter(|clash| clash.actions.len() > 1).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn opens_with_alt_space_on_mac() {
        assert_eq!(defaults(Platform::Mac)["toggle"], "Alt+Space");
    }

    #[test]
    fn opens_with_ctrl_shift_space_on_windows() {
        assert_eq!(defaults(Platform::Windows)["toggle"], "Ctrl+Shift+Space");
    }

    #[test]
    fn linux_uses_the_windows_keys_because_alt_space_opens_the_window_menu() {
        assert_eq!(defaults(Platform::Linux), defaults(Platform::Windows));
    }

    #[test]
    fn each_platform_is_named_as_the_overlay_names_it() {
        assert_eq!(Platform::Mac.name(), "mac");
        assert_eq!(Platform::Windows.name(), "windows");
        assert_eq!(Platform::Linux.name(), "linux");
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn linux_is_detected_on_linux() {
        assert_eq!(Platform::current(), Platform::Linux);
    }

    #[test]
    fn panel_keys_use_cmd_on_mac_and_ctrl_on_windows() {
        assert_eq!(defaults(Platform::Mac)["pause"], "Cmd+P");
        assert_eq!(defaults(Platform::Windows)["pause"], "Ctrl+P");
    }

    #[test]
    fn every_action_has_a_default_and_none_clash() {
        for platform in [Platform::Mac, Platform::Windows, Platform::Linux] {
            let bindings = defaults(platform);
            assert_eq!(bindings.len(), ACTIONS.len());
            assert!(find_clashes(&bindings).is_empty());
        }
    }

    #[test]
    fn only_the_open_shortcut_is_global() {
        let global: Vec<_> = global_bindings(&defaults(Platform::Mac)).into_keys().collect();
        assert_eq!(global, ["toggle"]);
    }

    #[test]
    fn a_changed_shortcut_replaces_its_default() {
        let changed = BTreeMap::from([("pause".to_string(), "Ctrl+Alt+K".to_string())]);
        let bindings = resolve(Platform::Mac, &changed);
        assert_eq!(bindings["pause"], "Ctrl+Alt+K");
        assert_eq!(bindings["mic"], "Cmd+D");
    }

    #[test]
    fn a_change_for_an_unknown_action_is_ignored() {
        let changed = BTreeMap::from([("steps".to_string(), "Ctrl+Alt+S".to_string())]);
        assert_eq!(resolve(Platform::Mac, &changed).len(), ACTIONS.len());
    }

    #[test]
    fn two_actions_on_the_same_keys_clash() {
        let changed = BTreeMap::from([("mic".to_string(), "cmd+p".to_string())]);
        let clashes = find_clashes(&resolve(Platform::Mac, &changed));
        assert_eq!(clashes.len(), 1);
        assert_eq!(clashes[0].actions, ["mic", "pause"]);
    }
}
