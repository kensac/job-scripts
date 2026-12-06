import { test } from "node:test";
import assert from "node:assert/strict";
import { DIRECT_API, InstanceStore, WEB_APP_API } from "../background/instance.js";
import { BRIDGE_ID, BRIDGE_SCRIPT, createConnection } from "../background/connection.js";

const EXT = "chrome-extension://abc/";
const TOKEN = "aaaaaaaaaaaaaaaaaaaaaaaa";
type Conn = { url: string; token: string | null; headers: Record<string, string>; api: string };

// Chrome's answer for a host: every https host is in the manifest; others only when granted.
// `serves` is the API root the instance routes; any other answers 404.
function harness({ preset = "", granted = [] as string[], accepts = (_c: Conn) => true as boolean | null | "throw", closed = [] as number[], serves = WEB_APP_API as string | null } = {}) {
  const local: Record<string, unknown> = {};
  const session: Record<string, unknown> = {};
  const store = (data: Record<string, unknown>) => ({
    async get(key: string | null) { return key === null ? { ...data } : { [key]: data[key] }; },
    async set(values: Record<string, unknown>) { Object.assign(data, structuredClone(values)); },
    async remove(key: string) { delete data[key]; },
  });
  const instances = new InstanceStore(store(local), preset);
  const log: unknown[][] = [];
  const registered = new Map<string, unknown>();
  let ids = 0;
  let clock = 1_000_000;
  const handle = createConnection({
    instances,
    session: store(session),
    call: async (msg: { path: string }, conn: Conn) => {
      log.push(["call", msg.path, conn]);
      const verdict = accepts(conn);
      if (verdict === "throw") throw new TypeError("Failed to fetch");
      if (conn.api !== serves) return { ok: false, status: 404, error: "not JSON (text/html)" };
      return verdict === true ? { ok: true, json: {} } : verdict === false ? { ok: false, status: 401, reconnect: `${conn.url}/extension` } : { ok: false, status: 502 };
    },
    permissions: { contains: async ({ origins }: { origins: string[] }) => origins.every((o) => o.startsWith("https://") || granted.includes(o)) },
    scripting: {
      getRegisteredContentScripts: async ({ ids: wanted }: { ids: string[] }) => wanted.filter((id) => registered.has(id)).map((id) => ({ id })),
      unregisterContentScripts: async ({ ids: gone }: { ids: string[] }) => { for (const id of gone) registered.delete(id); },
      registerContentScripts: async (scripts: { id: string }[]) => { for (const s of scripts) registered.set(s.id, s); },
    },
    tabs: {
      query: async (q: unknown) => { log.push(["query", q]); return [{ id: 9 }]; },
      sendMessage: async (...args: unknown[]) => { log.push(["send", ...args]); },
      update: async (...args: unknown[]) => { log.push(["focus", ...args]); },
    },
    windows: {
      create: async (opts: unknown) => { log.push(["window", opts]); return { id: 76 + ids }; },
      remove: async (id: number) => { log.push(["close", id]); },
      get: async (id: number) => { if (closed.includes(id)) throw new Error("No window"); return { id }; },
    },
    extensionUrl: EXT,
    version: "0.6.0 · abc · built 2026-12-05",
    newId: () => `id${++ids}`,
    now: () => clock,
    beforeSwitch: async (previous: Conn | null) => { log.push(["before", previous?.url ?? null]); },
    afterSwitch: async (next: Conn | null) => { log.push(["after", next?.url ?? null]); },
  });
  return { ...handle, instances, log, registered, session, tick: (ms: number) => { clock += ms; } };
}

const page = (url: string, tabId = 3) => ({ tab: { id: tabId }, frameId: 0, url });
const extensionPage = { url: `${EXT}options.html`, tab: { id: 12 } };
const status = (url: string) => ({ kind: "instance", action: "status", url });

test("a setup page hears whether the extension is paired with it and accepted, never which other instance", async () => {
  const { handle, log } = harness();
  const before = await handle(status("https://tracker.example/app"), page("https://tracker.example/app/extension"));
  assert.deepEqual(before, { ok: true, installed: true, version: "0.6.0 · abc · built 2026-12-05", connected: false, paired: false, signedIn: null });
  assert.deepEqual(log, [], "no request goes to an instance the extension is not connected to");
});

test("a preset install that never paired is connected but not paired", async () => {
  const { handle } = harness({ preset: "https://tracker.example/app" });
  const got = await handle(status("https://tracker.example/app"), page("https://tracker.example/app/extension"));
  assert.equal(got.connected, true);
  assert.equal(got.paired, false);
  assert.equal(got.signedIn, true);
  const elsewhere = await handle(status("https://other.example"), page("https://other.example/extension"));
  assert.equal(JSON.stringify(elsewhere).includes("tracker.example"), false);
});

test("a page may speak only for its own origin, from its top frame", async () => {
  const { handle, log, session } = harness();
  const msg = { kind: "instance", action: "pair", url: "https://tracker.example", token: TOKEN };
  for (const sender of [
    page("https://evil.example/extension"),
    { ...page("https://tracker.example/extension"), frameId: 2 },
    { frameId: 0, url: "https://tracker.example/extension" },
  ]) {
    assert.equal((await handle(msg, sender)).ok, false);
  }
  assert.equal((await handle({ ...msg, token: "no" }, page("https://tracker.example/extension"))).ok, false);
  assert.deepEqual(log, []);
  assert.deepEqual(session, {});
});

test("Pair on a setup page only opens the confirmation window; nothing is stored until the person confirms", async () => {
  const { handle, log, instances, session } = harness();
  assert.deepEqual(await handle({ kind: "instance", action: "pair", url: "https://tracker.example/app", token: TOKEN }, page("https://tracker.example/app/extension", 5)), { ok: true });
  const [kind, opts] = log[0] as [string, { url: string; type: string }];
  assert.equal(kind, "window");
  assert.equal(opts.type, "popup");
  assert.equal(opts.url, `${EXT}options.html?pairing=id1`);
  assert.equal(await instances.current(), null);
  // The confirmation page learns the host, never the token.
  assert.deepEqual(await handle({ kind: "instance", action: "pending", id: "id1" }, extensionPage), { ok: true, url: "https://tracker.example/app" });
  assert.deepEqual(session["pairing:id1"], { url: "https://tracker.example/app", token: TOKEN, tabId: 5, windowId: 77, at: 1_000_000 });
});

test("a page asking again replaces its earlier window instead of stacking them, and not at once", async () => {
  const { handle, log, session, tick } = harness();
  const ask = { kind: "instance", action: "pair", url: "https://tracker.example", token: TOKEN };
  await handle(ask, page("https://tracker.example/extension", 5));
  assert.equal((await handle(ask, page("https://tracker.example/extension", 5))).ok, false, "too soon");
  assert.deepEqual(Object.keys(session), ["pairing:id1"]);
  tick(5000);
  await handle(ask, page("https://tracker.example/extension", 5));
  assert.deepEqual(Object.keys(session), ["pairing:id2"]);
  assert.deepEqual(log.filter((e) => e[0] === "close"), [["close", 77]]);
});

test("confirming checks the token with the instance, stores it with the headers, and tells the setup page", async () => {
  const { handle, log, instances, registered, session } = harness({ preset: "https://old.example" });
  await handle({ kind: "instance", action: "pair", url: "https://tracker.example/app", token: TOKEN }, page("https://tracker.example/app/extension", 5));
  log.length = 0;
  const got = await handle({ kind: "instance", action: "confirm", id: "id1", headers: [["CF-Access-Client-Id", "id.access"]] }, extensionPage);
  assert.deepEqual(got, { ok: true, url: "https://tracker.example/app" });
  const paired = { url: "https://tracker.example/app", token: TOKEN, headers: { "CF-Access-Client-Id": "id.access" }, api: WEB_APP_API };
  assert.deepEqual(await instances.current(), paired);
  assert.equal(registered.size, 0, "the manifest bridge already covers https");
  assert.deepEqual(session, {});
  assert.deepEqual(log, [
    ["call", "user/settings", paired],
    ["before", "https://old.example"],
    ["after", "https://tracker.example/app"],
    ["query", { url: ["https://old.example/*", "https://tracker.example/*"] }],
    ["send", 9, { kind: "instance-changed" }, { frameId: 0 }],
    ["send", 5, { kind: "instance-paired", outcome: "paired" }, { frameId: 0 }],
    ["focus", 5, { active: true }],
  ]);
  // The extension's pages see the connection, never the token.
  const shown = await handle({ kind: "instance", action: "get" }, extensionPage);
  assert.deepEqual(shown, { ok: true, url: "https://tracker.example/app", paired: true, headers: paired.headers, api: "/api/v1/", preset: "https://old.example" });
});

test("a token the instance refuses is not stored, and the request stays open to retry", async () => {
  const { handle, instances, session } = harness({ accepts: () => false });
  await handle({ kind: "instance", action: "pair", url: "https://tracker.example", token: TOKEN }, page("https://tracker.example/extension", 5));
  const got = await handle({ kind: "instance", action: "confirm", id: "id1", headers: [] }, extensionPage);
  assert.equal(got.ok, false);
  assert.match(got.error!, /refused this access token/);
  assert.equal(await instances.current(), null);
  assert.ok(session["pairing:id1"]);
});

test("Cancel, or closing the window, declines and tells the setup page to revoke the token", async () => {
  const { handle, windowClosed, log, session, instances } = harness();
  await handle({ kind: "instance", action: "pair", url: "https://tracker.example", token: TOKEN }, page("https://tracker.example/extension", 5));
  await windowClosed(77);
  assert.deepEqual(log.at(-1), ["send", 5, { kind: "instance-paired", outcome: "declined" }, { frameId: 0 }]);
  assert.deepEqual(session, {});
  assert.equal((await handle({ kind: "instance", action: "confirm", id: "id1", headers: [] }, extensionPage)).ok, false);
  assert.equal(await instances.current(), null);
});

test("only the extension's own pages read or change the connection", async () => {
  const { handle, instances } = harness();
  for (const action of ["get", "connect", "confirm", "forget", "pending"]) {
    assert.equal((await handle({ kind: "instance", action, url: "https://evil.example", token: TOKEN, id: "id1" }, page("https://evil.example/"))).ok, false, action);
  }
  assert.equal(await instances.current(), null);
});

test("pairing by hand: an http host on the network needs Chrome's grant first, then gets the bridge", async () => {
  const refused = harness();
  const denied = await refused.handle({ kind: "instance", action: "connect", url: "http://192.168.1.20:8080", token: TOKEN, headers: {} }, extensionPage);
  assert.equal(denied.ok, false);
  assert.match(denied.error!, /not allowed/);
  assert.equal(await refused.instances.current(), null);
  assert.deepEqual(refused.log, [], "nothing is sent to a host Chrome has not granted");

  const { handle, registered, instances } = harness({ granted: ["http://192.168.1.20/*"] });
  assert.equal((await handle({ kind: "instance", action: "connect", url: "http://192.168.1.20:8080", token: TOKEN, headers: {} }, extensionPage)).ok, true);
  assert.deepEqual(registered.get(BRIDGE_ID), { id: BRIDGE_ID, matches: ["http://192.168.1.20/*"], js: [BRIDGE_SCRIPT], runAt: "document_idle" });
  assert.equal((await handle({ kind: "instance", action: "connect", url: "https://tracker.example", token: TOKEN, headers: [["Bad Name", "x"]] }, extensionPage)).ok, false);
  assert.equal((await instances.current())?.url, "http://192.168.1.20:8080");
  // Forgetting drops the bridge registered for that host, and the build's preset (none here) applies.
  assert.equal((await handle({ kind: "instance", action: "forget" }, extensionPage)).ok, true);
  assert.equal(registered.size, 0);
  assert.equal(await instances.current(), null);
});

test("an instance that cannot be reached is not paired", async () => {
  const { handle, instances } = harness({ accepts: () => null });
  const got = await handle({ kind: "instance", action: "connect", url: "https://tracker.example", token: TOKEN, headers: {} }, extensionPage);
  assert.match(got.error!, /Could not reach/);
  assert.equal(await instances.current(), null);
});

test("an unreachable instance keeps the request open to retry, and a window closed meanwhile declines", async () => {
  const { handle, instances, session, log } = harness({ accepts: () => "throw" });
  await handle({ kind: "instance", action: "pair", url: "https://tracker.example", token: TOKEN }, page("https://tracker.example/extension", 5));
  const got = await handle({ kind: "instance", action: "confirm", id: "id1", headers: [] }, extensionPage);
  assert.match(got.error!, /Could not reach/);
  assert.ok(session["pairing:id1"], "still there to retry");
  assert.equal(await instances.current(), null);
  assert.deepEqual(await handle(status("https://tracker.example"), page("https://tracker.example/extension")),
    { ok: true, installed: true, version: "0.6.0 · abc · built 2026-12-05", connected: false, paired: false, signedIn: null });

  const gone = harness({ accepts: () => false, closed: [77] });
  await gone.handle({ kind: "instance", action: "pair", url: "https://tracker.example", token: TOKEN }, page("https://tracker.example/extension", 5));
  await gone.handle({ kind: "instance", action: "confirm", id: "id1", headers: [] }, extensionPage);
  assert.deepEqual(gone.session, {});
  assert.deepEqual(gone.log.at(-1), ["send", 5, { kind: "instance-paired", outcome: "declined" }, { frameId: 0 }]);
  assert.equal(log.some((e) => e[0] === "before"), false);
});

test("disconnecting addresses waiting reports to the instance they were captured for first", async () => {
  const { handle, log } = harness({ preset: "https://preset.example" });
  await handle({ kind: "instance", action: "connect", url: "https://tracker.example", token: TOKEN, headers: {} }, extensionPage);
  log.length = 0;
  await handle({ kind: "instance", action: "forget" }, extensionPage);
  assert.deepEqual(log[0], ["before", "https://tracker.example"]);
  assert.deepEqual(log[1], ["after", "https://preset.example"]);
});

const connect = (url: string) => ({ kind: "instance", action: "connect", url, token: TOKEN, headers: {} });
const probed = (log: unknown[][]) => log.filter((e) => e[0] === "call").map((e) => (e[2] as Conn).api);

test("an API served directly answers at /v1/ once the web app's /api/v1/ 404s, and that root is stored", async () => {
  const { handle, instances, log } = harness({ serves: DIRECT_API, granted: ["http://192.168.1.20/*"] });
  assert.deepEqual(await handle(connect("http://192.168.1.20:8611"), extensionPage), { ok: true, url: "http://192.168.1.20:8611" });
  assert.deepEqual(probed(log), [WEB_APP_API, DIRECT_API], "the web app's root first, then the API's own");
  assert.deepEqual(await instances.current(), { url: "http://192.168.1.20:8611", token: TOKEN, headers: {}, api: DIRECT_API });
  // Later calls, the status probe among them, go to the stored root alone.
  log.length = 0;
  const got = await handle(status("http://192.168.1.20:8611"), page("http://192.168.1.20:8611/extension"));
  assert.equal(got.signedIn, true);
  assert.deepEqual(probed(log), [DIRECT_API]);
});

test("a web app that answers at /api/v1/ is stored there without trying the API's root", async () => {
  const { handle, instances, log } = harness();
  assert.equal((await handle(connect("https://tracker.example"), extensionPage)).ok, true);
  assert.deepEqual(probed(log), [WEB_APP_API]);
  assert.equal((await instances.current())?.api, WEB_APP_API);
});

test("only a 404 moves the probe on: a refusal or an outage at /api/v1/ settles it there", async () => {
  for (const [verdict, error] of [[false, /refused this access token/], [null, /Could not reach/], ["throw", /Could not reach/]] as const) {
    const { handle, instances, log } = harness({ accepts: () => verdict });
    const got = await handle(connect("https://tracker.example"), extensionPage);
    assert.match(got.error!, error);
    assert.deepEqual(probed(log), [WEB_APP_API]);
    assert.equal(await instances.current(), null);
  }
});

test("an address where neither root is routed cannot be reached, and nothing is stored", async () => {
  const { handle, instances, log } = harness({ serves: null });
  const got = await handle(connect("https://tracker.example"), extensionPage);
  assert.match(got.error!, /Could not reach Job Tracker at https:\/\/tracker.example/);
  assert.deepEqual(probed(log), [WEB_APP_API, DIRECT_API]);
  assert.equal(await instances.current(), null);
});
