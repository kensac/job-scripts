import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { API_ROOTS, DIRECT_API, WEB_APP_API, apiRoot, extensionRoute } from "../background/instance.js";

// Every path the extension asks for has to land on a route the API serves,
// at either root an instance can serve it from. At the web app,
// `<url>/api/<path>` forwards unchanged to the API's `/<path>`
// (web/app/api/[...path]/route.ts); an API addressed directly is `<url>`
// itself. The API's routes are the paths in openapi.json.

const ROOT = join(import.meta.dirname, "..", "..");
const EXTENSION = join(ROOT, "extension");
const ROUTES = Object.keys(JSON.parse(readFileSync(join(ROOT, "openapi.json"), "utf8")).paths);
const INSTANCE = "https://tracker.example/app";
const AT = { [WEB_APP_API]: "the web app", [DIRECT_API]: "the API itself" } as Record<string, string>;

/** The path the API sees for a URL under the instance, as served at an API root. */
function forwarded(url: string, api: string): string {
  const prefix = api === WEB_APP_API ? `${INSTANCE}/api/` : `${INSTANCE}/`;
  assert.ok(url.startsWith(prefix), `${url} is not under ${prefix}`);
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

test("every API path in the extension's source reaches an API route at either root", () => {
  const paths = sourcePaths();
  assert.ok(paths.has("user/settings"), "the pairing probe is among the paths found");
  assert.ok(paths.size >= 10, `found only ${paths.size} paths`);
  assert.deepEqual(Object.keys(AT), API_ROOTS);
  for (const api of API_ROOTS) {
    const conn = { url: INSTANCE, api };
    for (const [path, file] of paths) {
      const target = forwarded(apiRoot(conn) + path, api);
      assert.ok(route(target), `${file}: ${path} through ${AT[api]} goes to ${target}, which the API does not serve`);
    }
  }
});

test("the pairing probe, the report chunks, and the public switches and tables reach their routes at either root", () => {
  for (const api of API_ROOTS) {
    const conn = { url: INSTANCE, api };
    const at = (url: string) => route(forwarded(url, api));
    assert.equal(at(apiRoot(conn) + "user/settings"), "/v1/user/settings", api);
    assert.equal(at(apiRoot(conn) + "user/apply/report-uploads/abc/chunks/0"),
      "/v1/user/apply/report-uploads/{upload_id}/chunks/{chunk_index}", api);
    assert.equal(at(apiRoot(conn) + "user/apply/report-uploads/abc/complete"),
      "/v1/user/apply/report-uploads/{upload_id}/complete", api);
    assert.equal(at(extensionRoute(conn, "config")), "/v1/extension/config", api);
    assert.equal(at(extensionRoute(conn, "table")), "/v1/extension/table", api);
  }
});
