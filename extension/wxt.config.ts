import { readFileSync } from "node:fs";
import { defineConfig } from "wxt";
import { versionName } from "./build-version";

const { version } = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as { version: string };

export default defineConfig({
  imports: false,
  manifest: {
    name: "Job Tracker Apply",
    version_name: versionName(version, import.meta.dirname),
    description: "Fill application forms from your Job Tracker profile and saved answers.",
    permissions: ["storage", "scripting", "alarms", "unlimitedStorage"],
    // The queue enumerates keys without loading every saved report.
    minimum_chrome_version: "130",
    host_permissions: ["https://*/*", "https://www.kanishksachdev.com/*", "https://boards-api.greenhouse.io/*", "https://boards-api.eu.greenhouse.io/*"],
    action: { default_title: "Job Tracker Apply" },
    // Chrome lets an extension suggest four shortcuts; these are three. The
    // person rebinds them at chrome://extensions/shortcuts.
    commands: {
      _execute_action: { suggested_key: { default: "Alt+Shift+J" }, description: "Open Job Tracker" },
      "open-next-job": { suggested_key: { default: "Alt+Shift+N" }, description: "Open the next job in your apply queue" },
      "autofill-page": { suggested_key: { default: "Alt+Shift+F" }, description: "Autofill the application on this page" },
    },
    web_accessible_resources: [{ resources: ["panel.css"], matches: ["https://*/*"], use_dynamic_url: true }],
  },
});
