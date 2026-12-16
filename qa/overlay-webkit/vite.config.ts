import { defineConfig } from "vite";

// Builds the harness page into a folder the Swift driver serves from memory (no server).
export default defineConfig({
  root: new URL("./page", import.meta.url).pathname,
  base: "./",
  logLevel: "warn",
  build: { target: "es2022", outDir: process.env["QA_OUT"] ?? "../../../dist/qa-overlay-webkit", emptyOutDir: true },
});
