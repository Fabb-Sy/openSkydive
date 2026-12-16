import { invoke } from "@tauri-apps/api/core";
import type { Platform } from "../core/shortcuts";
import type { AppNotes, HistoryItem, KeyStatus, Settings, SettingsApi, UpdateStatus } from "./api";

/** Rejects with the core's reason as a message a person can read. */
async function notesCall(command: string, args: Record<string, unknown>): Promise<AppNotes> {
  try {
    return await invoke<AppNotes>(command, args);
  } catch (error) {
    throw new Error(String(error));
  }
}

export function tauriSettingsApi(platform: Platform): SettingsApi {
  return {
    load: () => invoke<Settings>("get_settings"),
    save: async (settings) => {
      try {
        await invoke("save_settings", { settings });
      } catch (error) {
        throw new Error(String(error));
      }
    },
    bindings: () => invoke<Record<string, string>>("get_bindings"),
    platform: () => platform,
    history: () => invoke<HistoryItem[]>("list_history"),
    clearHistory: () => invoke<void>("clear_history"),
    keyStatus: () => invoke<KeyStatus>("key_status"),
    storeKey: (variable, key) => invoke<void>("store_key", { variable, key }),
    updateStatus: () => invoke<UpdateStatus>("update_status"),
    openUpdate: async () => {
      try {
        await invoke("open_update");
      } catch (error) {
        throw new Error(String(error));
      }
    },
    appNotes: () => notesCall("get_app_notes", {}),
    addAppNote: (app, note) => notesCall("add_app_note", { app, note }),
    removeAppNote: (app, index) => notesCall("remove_app_note", { app, index }),
    setNeverSendNotes: (on) => notesCall("set_never_send_notes", { on }),
  };
}
