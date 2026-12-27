import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { defineConfig } from "wxt";
import { versionName } from "./build-version";
import { instanceUrl } from "./background/instance.js";

const { version } = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as { version: string };

// A build connects to whatever instance the person chooses. JT_INSTANCE_URL
// presets one, used until the person connects (README, "Connect it"); a
// value that is not an instance URL fails the build rather than shipping an
// extension that calls nowhere.
const presetInput = process.env.JT_INSTANCE_URL?.trim() || "";
const preset = presetInput ? instanceUrl(presetInput) : "";
if (preset === null) throw new Error(`JT_INSTANCE_URL is not an http(s) URL without query or fragment: ${presetInput}`);

// What every bundle of this build carries, so a content script can tell a
// background worker left over from another build (runtime/worker-build.ts).
// The version name alone repeats across builds of one commit.
const name = versionName(version, import.meta.dirname);
const build = `${name} · ${randomUUID()}`;

export default defineConfig({
  imports: false,
  vite: () => ({ define: { __JT_INSTANCE_URL__: JSON.stringify(preset), __JT_BUILD__: JSON.stringify(build) } }),
  manifest: {
    name: "Job Tracker Apply",
    version_name: name,
    description: "Fill application forms from your Job Tracker profile and saved answers.",
    permissions: ["storage", "scripting", "alarms", "unlimitedStorage"],
    // The queue enumerates keys without loading every saved report.
    minimum_chrome_version: "130",
    // Every https host, because forms are read on any employer's site, which
    // also covers any https Job Tracker; the person's own machine, for an
    // instance run there; and Greenhouse's form API, named because the worker
    // calls it. A plain-http instance elsewhere is asked for when connecting.
    host_permissions: ["https://*/*", "http://localhost/*", "http://127.0.0.1/*", "https://boards-api.greenhouse.io/*"],
    optional_host_permissions: ["http://*/*"],
    action: { default_title: "Job Tracker Apply" },
    // Chrome lets an extension suggest four shortcuts; these are three. The
    // person rebinds them at chrome://extensions/shortcuts.
    commands: {
      _execute_action: { suggested_key: { default: "Alt+Shift+J" }, description: "Open Job Tracker" },
      "open-next-job": { suggested_key: { default: "Alt+Shift+N" }, description: "Open the next job in your apply queue" },
      "autofill-page": { suggested_key: { default: "Alt+Shift+F" }, description: "Autofill the application on this page" },
    },
    // worker-check.html is loaded in a hidden frame when the worker is not
    // this build's, to reload the extension (runtime/worker-build.ts).
    web_accessible_resources: [{ resources: ["panel.css", "worker-check.html"], matches: ["https://*/*"], use_dynamic_url: true }],
  },
});
// A scoped CI run.
