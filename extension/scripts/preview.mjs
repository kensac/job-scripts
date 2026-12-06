import { build } from "esbuild";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
await build({
  entryPoints: [new URL("../tests/browser/isolated-fill.ts", import.meta.url).pathname],
  bundle: true,
  format: "iife",
  outfile: new URL("../.output/isolated-fill.js", import.meta.url).pathname,
});
await build({
  stdin: {
    contents: 'export { startApplication } from "./runtime/application.js"; export { Operation } from "./runtime/operation.ts"; export { SubmissionStore } from "./background/submissions.js";',
    resolveDir: root,
  },
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/preview.js", import.meta.url).pathname,
});
await build({
  stdin: { contents: 'export { mountPopup } from "./ui/popup.tsx";', resolveDir: root, loader: "ts" },
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/popup-preview.js", import.meta.url).pathname,
});
await build({
  entryPoints: [new URL("../tests/browser/field-fixture.tsx", import.meta.url).pathname],
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/field-fixture.js", import.meta.url).pathname,
});
await build({
  entryPoints: [new URL("../tests/browser/autosave-fixture.tsx", import.meta.url).pathname],
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/autosave-fixture.js", import.meta.url).pathname,
});
await build({
  entryPoints: [new URL("../tests/browser/location-fixture.tsx", import.meta.url).pathname],
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/location-fixture.js", import.meta.url).pathname,
});
await build({
  entryPoints: [new URL("../tests/browser/lever-location-fixture.ts", import.meta.url).pathname],
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/lever-location-fixture.js", import.meta.url).pathname,
});
await build({
  entryPoints: [new URL("../tests/browser/greenhouse-location-fixture.tsx", import.meta.url).pathname],
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/greenhouse-location-fixture.js", import.meta.url).pathname,
});
await build({
  stdin: { contents: 'export { mountOptions } from "./ui/options.tsx";', resolveDir: root, loader: "ts" },
  bundle: true,
  format: "esm",
  outfile: new URL("../.output/options-preview.js", import.meta.url).pathname,
});
