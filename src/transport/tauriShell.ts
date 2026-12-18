import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { Shell } from "./tauriTransport";

/** The real desktop shell. Thin by design: everything it does is a call into Tauri. */
export const tauriShell: Shell = {
  invoke: (command, args) => invoke(command, args),
  listen(event, handler) {
    const pending = listen<string>(event, (message) => handler(message.payload));
    return () => void pending.then((unlisten) => unlisten());
  },
};

/** Listens for `event`; the promise settles once the listener is in place. */
export function listenJson<T>(event: string, handler: (payload: T) => void): Promise<void> {
  return listen<T>(event, (message) => handler(message.payload)).then(() => undefined);
}

export const inTauri = (): boolean => "__TAURI_INTERNALS__" in window;
