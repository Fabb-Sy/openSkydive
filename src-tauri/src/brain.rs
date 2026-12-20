//! The Qwen Omni brain as the person's choice in Settings (`Settings::task_model`): what the bridge is told, what the
//! brain needs, and when it may be picked. Only `save_settings`, from the Settings window, changes the choice: no
//! voice intent, MCP client or remote action reaches it. Private mode keeps it off (`Settings::brain`).
//!
//! Its DashScope key, region and workspace are read where the core reads a model's key: this process's environment,
//! then the login shell. They are handed to the bridge only while the brain is in effect, and never written anywhere.

use serde::Serialize;

use crate::settings::{Settings, TaskModel};

/// The bridge's variable (`live_brain.BRAIN_VARIABLE`) and the one value that turns the brain on.
pub const BRAIN_VARIABLE: &str = "OPENSKYDIVE_BRAIN";
pub const QWEN_OMNI: &str = "qwen-omni";
/// What the brain may spend in one bridge's life, in dollars (`live_brain.CAP_VARIABLE`, `DEFAULT_CAP_USD`).
pub const CAP_VARIABLE: &str = "OPENSKYDIVE_BRAIN_CAP_USD";
pub const DEFAULT_CAP_USD: f64 = 0.5;
/// What the brain needs to reach the person's Model Studio workspace.
pub const NEEDS: [&str; 3] = ["DASHSCOPE_API_KEY", "DASHSCOPE_REGION", "DASHSCOPE_WORKSPACE_ID"];
pub const PRIVATE: &str = "Qwen Omni is off in Private mode.";

/// The bridge's brain variable for these settings. Always set, empty unless the brain is in effect, so a value the app
/// itself was started with never turns the brain on: the Settings window is the only way.
pub fn choice_env(settings: &Settings) -> (String, String) {
    let value = if settings.brain() { QWEN_OMNI } else { "" };
    (BRAIN_VARIABLE.into(), value.into())
}

/// The DashScope variables to hand the bridge while the brain is in effect; none otherwise.
pub fn credentials(settings: &Settings, lookup: &dyn Fn(&str) -> Option<String>) -> Vec<(String, String)> {
    if !settings.brain() {
        return vec![];
    }
    NEEDS
        .iter()
        .filter_map(|name| lookup(name).filter(|value| !value.is_empty()).map(|value| ((*name).into(), value)))
        .collect()
}

/// The variables the brain needs that are not set.
pub fn missing(lookup: &dyn Fn(&str) -> Option<String>) -> Vec<&'static str> {
    NEEDS
        .into_iter()
        .filter(|name| lookup(name).is_none_or(|value| value.is_empty()))
        .collect()
}

/// Whether going from `before` to `after` may be saved: picking the brain is refused in Private mode and without the
/// DashScope variables. Leaving it, or keeping an earlier pick, is always allowed.
pub fn check(before: &Settings, after: &Settings, lookup: &dyn Fn(&str) -> Option<String>) -> Result<(), String> {
    if after.task_model != TaskModel::QwenOmni || before.task_model == TaskModel::QwenOmni {
        return Ok(());
    }
    if after.private_mode {
        return Err(PRIVATE.into());
    }
    let missing = missing(lookup);
    if !missing.is_empty() {
        return Err(format!("Qwen Omni needs {} set in your shell.", missing.join(", ")));
    }
    Ok(())
}

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Status {
    /// The brain can be picked: every variable it needs is set.
    pub available: bool,
    pub missing: Vec<&'static str>,
    pub cap_usd: f64,
}

/// What the Settings window shows next to the choice. Only names, never a value.
pub fn status(lookup: &dyn Fn(&str) -> Option<String>) -> Status {
    let missing = missing(lookup);
    let cap_usd = lookup(CAP_VARIABLE)
        .and_then(|value| value.trim().parse::<f64>().ok())
        .filter(|cap| cap.is_finite() && *cap >= 0.0)
        .unwrap_or(DEFAULT_CAP_USD);
    Status { available: missing.is_empty(), missing, cap_usd }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn all(name: &str) -> Option<String> {
        Some(format!("fake-{name}"))
    }

    fn none(_: &str) -> Option<String> {
        None
    }

    fn brain() -> Settings {
        Settings { task_model: TaskModel::QwenOmni, ..Settings::default() }
    }

    #[test]
    fn the_bridge_is_told_the_brain_only_while_it_is_in_effect() {
        assert_eq!(choice_env(&Settings::default()), (BRAIN_VARIABLE.into(), String::new()));
        assert_eq!(choice_env(&brain()), (BRAIN_VARIABLE.into(), QWEN_OMNI.into()));
        let private = Settings { private_mode: true, ..brain() };
        assert_eq!(choice_env(&private), (BRAIN_VARIABLE.into(), String::new()));
    }

    #[test]
    fn dashscope_variables_go_to_the_bridge_only_with_the_brain() {
        assert!(credentials(&Settings::default(), &all).is_empty());
        assert!(credentials(&Settings { private_mode: true, ..brain() }, &all).is_empty());
        let given = credentials(&brain(), &all);
        assert_eq!(given.iter().map(|(name, _)| name.as_str()).collect::<Vec<_>>(), NEEDS);
        assert!(credentials(&brain(), &none).is_empty());
    }

    #[test]
    fn picking_the_brain_is_refused_in_private_mode_and_without_credentials() {
        let before = Settings::default();
        assert_eq!(check(&before, &brain(), &all), Ok(()));
        let private_before = Settings { private_mode: true, ..before.clone() };
        let private_after = Settings { private_mode: true, ..brain() };
        assert_eq!(check(&private_before, &private_after, &all), Err(PRIVATE.into()));
        let error = check(&before, &brain(), &none).unwrap_err();
        assert!(error.contains("DASHSCOPE_API_KEY, DASHSCOPE_REGION, DASHSCOPE_WORKSPACE_ID"), "{error}");
        // Turning it off, and saving other settings with an earlier pick, always works.
        assert_eq!(check(&brain(), &before, &none), Ok(()));
        assert_eq!(check(&brain(), &Settings { private_mode: true, ..brain() }, &none), Ok(()));
    }

    #[test]
    fn the_status_names_what_is_missing_and_never_a_value() {
        let only_key = |name: &str| (name == "DASHSCOPE_API_KEY").then(|| "fake-key".to_string());
        let status = status(&only_key);
        assert!(!status.available);
        assert_eq!(status.missing, ["DASHSCOPE_REGION", "DASHSCOPE_WORKSPACE_ID"]);
        assert_eq!(status.cap_usd, DEFAULT_CAP_USD);
        assert!(!serde_json::to_string(&status).unwrap().contains("fake-key"));
        let capped = |name: &str| if name == CAP_VARIABLE { Some("0.2".into()) } else { all(name) };
        assert_eq!(status_of(&capped), (true, 0.2));
        let bad = |name: &str| if name == CAP_VARIABLE { Some("-1".into()) } else { all(name) };
        assert_eq!(status_of(&bad), (true, DEFAULT_CAP_USD));
    }

    fn status_of(lookup: &dyn Fn(&str) -> Option<String>) -> (bool, f64) {
        let found = status(lookup);
        (found.available, found.cap_usd)
    }
}
