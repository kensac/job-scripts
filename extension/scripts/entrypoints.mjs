import { readdir, readFile, mkdir, writeFile, unlink } from "node:fs/promises";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { tableProblems } from "../adapters/table-format.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const entries = path.join(root, "entrypoints");
await mkdir(entries, { recursive: true });
const expected = new Map();
expected.set("ashby-save-observer.content.ts", `// Built by scripts/entrypoints.mjs.
import { defineContentScript } from "wxt/utils/define-content-script";
import { observeAshbySaves } from "../runtime/ashby-save-events";
export default defineContentScript({
  matches: ["https://jobs.ashbyhq.com/*"],
  world: "MAIN",
  allFrames: true,
  runAt: "document_start",
  main: observeAshbySaves,
});
`);
const content = (name, matches, factory) => `// Built from the adapter registry by scripts/entrypoints.mjs.\nimport { defineContentScript } from "wxt/utils/define-content-script";\nimport { launch } from "../runtime/launch";\n${factory.imports}\nexport default defineContentScript({\n  matches: ${JSON.stringify(matches)},\n  allFrames: true,\n  runAt: "document_idle",\n  main(ctx) { return launch(ctx, ${factory.create}); },\n});\n`;
const hosts = JSON.parse(await readFile(path.join(root, "adapters/hosts.json"), "utf8"));
for (const [name, matches] of Object.entries(hosts)) {
  expected.set(`${name}.content.ts`, content(name, matches, {
    imports: `import { createAdapter } from "../adapters/${name}.js";`,
    create: "createAdapter",
  }));
}
// The recipe files, none once every system reads from a form table: git
// keeps no empty directory, so an absent one is none.
const recipeFiles = existsSync(path.join(root, "adapters/recipes"))
  ? (await readdir(path.join(root, "adapters/recipes"))).filter(f => f.endsWith(".json")).sort()
  : [];
// Form tables written here (adapters/tables, format in adapters/table-format.js).
const tables = [];
for (const file of (await readdir(path.join(root, "adapters/tables"))).filter(f => f.endsWith(".json")).sort()) {
  const table = JSON.parse(await readFile(path.join(root, "adapters/tables", file), "utf8"));
  const problems = tableProblems(table);
  if (problems.length) throw new Error(`adapters/tables/${file}: ${problems.join("; ")}`);
  if (file !== `${table.system}.json`) throw new Error(`adapters/tables/${file} names system ${table.system}`);
  if (expected.has(`${table.system}.content.ts`)) throw new Error(`Duplicate adapter: ${table.system}`);
  tables.push(table);
  expected.set(`${table.system}.content.ts`, content(table.system, table.pages, {
    imports: `import { createTableAdapter } from "../adapters/table.js";\nimport table from "../adapters/tables/${file}";`,
    create: "context => createTableAdapter(table, context)",
  }));
}
for (const file of recipeFiles) {
  const config = JSON.parse(await readFile(path.join(root, "adapters/recipes", file), "utf8"));
  const name = config.name.toLowerCase();
  if (expected.has(`${name}.content.ts`)) throw new Error(`Duplicate adapter: ${name}`);
  expected.set(`${name}.content.ts`, content(name, config.matches, {
    imports: `import { createRecipeAdapter } from "../adapters/recipe.js";\nimport recipe from "../adapters/recipes/${file}";`,
    create: "context => createRecipeAdapter([recipe], context)",
  }));
}
// The page detector (runtime/detect.ts) runs where no reader's pattern
// does and looks for the marks a recipe names in `embeddedPaths`. Its table
// is written beside the adapters so the background worker accepts only
// those names.
const detectors = [];
const covered = Object.values(hosts).flat();
for (const table of tables) {
  covered.push(...table.pages);
  if (table.marks?.length) detectors.push({ name: table.system, css: table.marks });
}
for (const file of recipeFiles) {
  const config = JSON.parse(await readFile(path.join(root, "adapters/recipes", file), "utf8"));
  covered.push(...config.matches);
  if (config.embeddedPaths?.length) detectors.push({ name: config.name.toLowerCase(), marks: config.embeddedPaths });
}
await writeFile(path.join(root, "adapters/detectors.generated.json"), JSON.stringify(detectors, null, 2) + "\n");
expected.set("reader-detector.content.ts", `// Built by scripts/entrypoints.mjs.
import { defineContentScript } from "wxt/utils/define-content-script";
import { watchForReader } from "../runtime/detect";
import { toWorker } from "../runtime/worker";
import { checkWorker } from "../runtime/worker-build";
import detectors from "../adapters/detectors.generated.json";
export default defineContentScript({
  matches: ["https://*/*"],
  excludeMatches: ${JSON.stringify([...new Set(covered)].sort())},
  allFrames: true,
  runAt: "document_idle",
  main() {
    // A refusal from a worker of another build reloads the extension once
    // (runtime/worker-build.ts) and this page gets its reader after it.
    watchForReader(detectors, name => {
      void toWorker({ kind: "reader-detected", name }).then(reply => {
        if (!reply?.ok && !reply?.stale) void checkWorker(toWorker);
      });
    });
  },
});
`);
// The bridge to a Job Tracker's setup page (runtime/instance-bridge.ts): every
// https page and the person's own machine, where an instance can be before
// the extension is connected to it. It does nothing on a page without the
// setup page's meta tag. A plain-http instance elsewhere gets it registered
// at connect time (background/connection.js), from this same file.
expected.set("instance-bridge.content.ts", `// Built by scripts/entrypoints.mjs.
import { defineContentScript } from "wxt/utils/define-content-script";
import { bridgeSetupPage } from "../runtime/instance-bridge";
import { toWorker } from "../runtime/worker";
export default defineContentScript({
  matches: ["https://*/*", "http://localhost/*", "http://127.0.0.1/*"],
  runAt: "document_idle",
  main() {
    bridgeSetupPage({
      send: message => toWorker(message),
      onChanged(callback) {
        const listener = (message: { kind?: string; outcome?: "paired" | "declined"; error?: string }) => {
          if (message?.kind === "instance-changed") callback();
          else if (message?.kind === "instance-paired" && message.outcome) callback({ outcome: message.outcome, ...(message.error ? { error: message.error } : {}) });
        };
        chrome.runtime.onMessage.addListener(listener);
        return () => chrome.runtime.onMessage.removeListener(listener);
      },
    });
  },
});
`);
for (const file of await readdir(entries)) {
  if (file.endsWith(".content.ts") && !expected.has(file)) await unlink(path.join(entries, file));
}
for (const [file, source] of expected) await writeFile(path.join(entries, file), source);
