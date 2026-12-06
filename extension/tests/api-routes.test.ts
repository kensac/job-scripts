import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { apiRoot, extensionRoute } from "../background/instance.js";

// Every path the extension asks for has to land on a route the API serves.
// The extension addresses the web app: `<url>/api/<path>` there forwards
// unchanged to the API's `/<path>` (web/app/api/[...path]/route.ts), and
// the API's routes are the paths in openapi.json.

const ROOT = join(import.meta.dirname, "..", "..");
const EXTENSION = join(ROOT, "extension");
const ROUTES = Object.keys(JSON.parse(readFileSync(join(ROOT, "openapi.json"), "utf8")).paths);
const INSTANCE = "https://tracker.example/app";

/** What the web app's proxy sends to the API for a URL under the instance. */
function forwarded(url: string): string {
  const prefix = `${INSTANCE}/api/`;
  assert.ok(url.startsWith(prefix), `${url} is not under the web app's /api/`);
  return `/${url.slice(prefix.length).split("?")[0]}`;
}

/** The API route a forwarded path reaches, or undefined. */
function route(path: string): string | undefined {
  const segments = path.split("/");
  return ROUTES.find((candidate) => {
    const parts = candidate.split("/");
    return parts.length === segments.length
      && parts.every((part, i) => (/^\{[^}]+\}$/.test(part) ? segments[i] !== "" : part === segments[i]));
  });
}

/** Every API path literal in the extension's source, `${...}` taken as one path segment. */
function sourcePaths(): Map<string, string> {
  const found = new Map<string, string>();
  const walk = (dir: string) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (!["node_modules", "tests", ".output", ".wxt"].includes(entry.name)) walk(full);
      } else if (/\.(js|ts|tsx)$/.test(entry.name)) {
        for (const match of readFileSync(full, "utf8").matchAll(/["`]((?:user|extension)\/[^"`?\s]*)/g)) {
          found.set(match[1]!.replace(/\$\{[^}]*\}/g, "1"), full.slice(EXTENSION.length + 1));
        }
      }
    }
  };
  walk(EXTENSION);
  return found;
}

test("every API path in the extension's source reaches an API route through the web app", () => {
  const paths = sourcePaths();
  assert.ok(paths.has("user/settings"), "the pairing probe is among the paths found");
  assert.ok(paths.size >= 10, `found only ${paths.size} paths`);
  for (const [path, file] of paths) {
    const target = forwarded(apiRoot(INSTANCE) + path);
    assert.ok(route(target), `${file}: ${path} goes to ${target}, which the API does not serve`);
  }
});

test("the pairing probe, the report chunks, and the public switches and tables reach their routes", () => {
  assert.equal(route(forwarded(apiRoot(INSTANCE) + "user/settings")), "/v1/user/settings");
  assert.equal(route(forwarded(apiRoot(INSTANCE) + "user/apply/report-uploads/abc/chunks/0")),
    "/v1/user/apply/report-uploads/{upload_id}/chunks/{chunk_index}");
  assert.equal(route(forwarded(apiRoot(INSTANCE) + "user/apply/report-uploads/abc/complete")),
    "/v1/user/apply/report-uploads/{upload_id}/complete");
  assert.equal(route(forwarded(extensionRoute(INSTANCE, "config"))), "/v1/extension/config");
  assert.equal(route(forwarded(extensionRoute(INSTANCE, "recipe"))), "/v1/extension/recipe");
});
