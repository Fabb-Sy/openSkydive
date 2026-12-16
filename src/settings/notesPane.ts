import { el } from "../ui/dom";
import type { AppNotes, NotesApi } from "./api";

const ABOUT =
  "Short notes the agent follows in one app, such as Mail: Sign emails with 'Best, Sam'. " +
  "A note goes to the model provider only with a request for that app: one that names the app, " +
  "or one you send while you are in it. Up to 10 apps, 5 notes each, 200 characters a note. " +
  "The check before risky steps never reads notes.";

/** The Settings pane that adds and removes notes for one app, and turns sending them off. */
export async function notesPane(into: HTMLElement, api: NotesApi): Promise<void> {
  const list = el("ul", { "data-part": "app-notes", class: "history" });
  const never = el("input", { type: "checkbox" });
  const app = el("input", { type: "text" });
  const note = el("input", { type: "text" });
  const add = el("button", { type: "button", class: "btn primary" }, ["Add note"]);

  let shown: AppNotes | null = null;

  /** Shows the notes a change returns; on refusal, the reason and the notes as they were before it. */
  const apply = async (change: Promise<AppNotes>): Promise<boolean> => {
    into.querySelector("[role=alert]")?.remove();
    try {
      fill(await change);
      return true;
    } catch (error) {
      if (shown !== null) fill(shown);
      into.append(el("p", { role: "alert", class: "alert" }, [error instanceof Error ? error.message : String(error)]));
      return false;
    }
  };

  const fill = (notes: AppNotes): void => {
    shown = notes;
    never.checked = notes.neverSend;
    if (notes.apps.length === 0) return void list.replaceChildren(el("li", { class: "empty" }, ["No notes yet."]));
    list.replaceChildren(
      ...notes.apps.map(({ app: name, notes: texts }) =>
        el("li", {}, [
          el("span", { class: "request" }, [name]),
          ...texts.map((text, index) => {
            const remove = el("button", { type: "button", class: "btn link", "aria-label": `Remove "${text}" from ${name}` }, ["Remove"]);
            remove.addEventListener("click", () => void apply(api.removeAppNote(name, index)));
            return el("span", { class: "summary" }, [text, " ", remove]);
          }),
        ]),
      ),
    );
  };

  never.addEventListener("change", () => void apply(api.setNeverSendNotes(never.checked)));
  add.addEventListener("click", async () => {
    if (await apply(api.addAppNote(app.value, note.value))) note.value = "";
  });

  const label = (text: string, control: HTMLElement, hint: string): HTMLElement =>
    el("label", { class: "field-row" }, [el("span", { class: "label" }, [text]), control, el("span", { class: "hint" }, [hint])]);

  into.append(
    el("p", { class: "hint" }, [ABOUT]),
    list,
    label("App", app, "As its name appears, for example Mail."),
    label("Note", note, "One short instruction, up to 200 characters."),
    add,
    label("Never send notes", never, "Your notes stay here, and none goes with any request."),
  );
  // Every change reads the file first, so none can succeed while it cannot be read.
  const readable = await apply(api.appNotes());
  never.disabled = add.disabled = !readable;
}
