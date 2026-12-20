// Pictures of the demo pages for the screen-to-voice probe: one PNG per page and seed at 1280x720, from a headless
// Chrome (no desktop). Usage: node qa/screen_probe/shots.mjs OUTDIR [seed | page:seed ...]  (the page server starts here)
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { openPage } from "../demo/cdp.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const [out, ...rest] = process.argv.slice(2);
// "page:seed" items; a bare number is a whiteboard seed. The inbox is the busy picture for upload sizes.
const items = (rest.length ? rest : ["12", "13", "14", "15", "inbox:12"]).map((a) => a.includes(":") ? a.split(":") : ["whiteboard", a]);
mkdirSync(out, { recursive: true });
const server = spawn("python3", [join(here, "../demo/server.py"), "--port", "0"], { stdio: ["pipe", "pipe", "inherit"] });
const base = await new Promise((ok) => server.stdout.once("data", (d) => ok(JSON.parse(String(d).split("\n")[0]).url)));
try {
  for (const [name, seed] of items) {
    const page = await openPage(`${base}${name}.html?level=normal&seed=${seed}&title=probe`, { width: 1280, height: 720 });
    const shot = await page.session.send("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(out, `${name}-${seed}.png`), Buffer.from(shot.data, "base64"));
    await page.close();
    console.log(name, seed, "ok");
  }
} finally {
  server.stdin.end(); server.kill();
}
