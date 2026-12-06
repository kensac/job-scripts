import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DIRECT_API, InstanceStore, INSTANCE_KEY, MAX_HEADERS, WEB_APP_API, apiRoot, bridgedByManifest, connection, extensionRoute, instanceHeaders,
  instanceUrl, originPattern, refusal, requestInit, setupPage, unencrypted, validToken,
} from "../background/instance.js";

const TOKEN = "aaaaaaaaaaaaaaaaaaaaaaaa";

function memory() {
  const data: Record<string, unknown> = {};
  return {
    data,
    async get(key: string) { return { [key]: data[key] }; },
    async set(values: Record<string, unknown>) { Object.assign(data, values); },
    async remove(key: string) { delete data[key]; },
  };
}

test("an instance URL has one form: origin and base path, no trailing slash", () => {
  assert.equal(instanceUrl("https://tracker.example/"), "https://tracker.example");
  assert.equal(instanceUrl("  https://tracker.example/app//  "), "https://tracker.example/app");
  assert.equal(instanceUrl("http://localhost:3000"), "http://localhost:3000");
  assert.equal(instanceUrl("HTTPS://Tracker.Example/App"), "https://tracker.example/App");
  for (const bad of ["", "tracker.example", "ftp://tracker.example", "javascript:alert(1)", "chrome://extensions",
    "https://user:pw@tracker.example", "https://tracker.example/?next=1", "https://tracker.example/#top"]) {
    assert.equal(instanceUrl(bad), null, bad);
  }
  assert.equal(instanceUrl(undefined), null);
});

test("every route hangs off the instance URL, at the API root it answered at", () => {
  const web = { url: "https://tracker.example/app", api: WEB_APP_API };
  assert.equal(apiRoot(web), "https://tracker.example/app/api/v1/");
  assert.equal(extensionRoute(web, "config"), "https://tracker.example/app/api/v1/extension/config");
  const direct = { url: "http://192.168.1.20:8611", api: DIRECT_API };
  assert.equal(apiRoot(direct), "http://192.168.1.20:8611/v1/");
  assert.equal(extensionRoute(direct, "table"), "http://192.168.1.20:8611/v1/extension/table");
  assert.equal(setupPage("https://tracker.example/app"), "https://tracker.example/app/extension");
});

test("a connection stored without an API root, or with one it does not know, is the web app's", () => {
  for (const api of [undefined, null, "/api/", "https://evil.example/v1/", "v1/"]) {
    const conn = connection({ url: "https://tracker.example", token: TOKEN, api });
    assert.equal(conn?.api, WEB_APP_API, String(api));
    assert.equal(apiRoot(conn!), "https://tracker.example/api/v1/");
  }
  assert.equal(apiRoot({ url: "https://tracker.example" }), "https://tracker.example/api/v1/");
  assert.equal(connection({ url: "https://tracker.example", token: TOKEN, api: DIRECT_API })?.api, DIRECT_API);
});

test("hosts: the permission pattern, where the bridge already runs, and what crosses a network in the clear", () => {
  assert.equal(originPattern("http://192.168.1.20:8080/jobs"), "http://192.168.1.20/*");
  assert.equal(originPattern("https://tracker.example/app"), "https://tracker.example/*");
  assert.equal(bridgedByManifest("https://tracker.example/app"), true);
  assert.equal(bridgedByManifest("http://localhost:8080"), true);
  assert.equal(bridgedByManifest("http://127.0.0.1:8080"), true);
  assert.equal(bridgedByManifest("http://192.168.1.20:8080"), false);
  assert.equal(unencrypted("http://jobs.lan"), true);
  assert.equal(unencrypted("http://localhost:3000"), false);
  assert.equal(unencrypted("https://jobs.lan"), false);
});

test("a token is opaque but bounded, and a header the extension or the browser owns is refused", () => {
  assert.equal(validToken(TOKEN), true);
  for (const bad of ["", "short", "has space in it 0123", "x".repeat(513), null]) assert.equal(validToken(bad), false);
  assert.deepEqual(instanceHeaders([["CF-Access-Client-Id", " id "], ["", ""]]), { headers: { "CF-Access-Client-Id": "id" } });
  assert.deepEqual(instanceHeaders({ "X-Proxy-Key": "k" }), { headers: { "X-Proxy-Key": "k" } });
  for (const [rows, problem] of [
    [[["Authorization", "Basic x"]], /sets Authorization itself/],
    [[["cookie", "a=b"]], /sets cookie itself/],
    [[["Bad Name", "x"]], /not a header name/],
    [[["Proxy-Authorization", "Basic x"]], /will not send it/],
    [[["Sec-Fetch-Site", "none"]], /will not send it/],
    [[["X-Key", "smart \u201cquote\u201d"]], /cannot be sent/],
    [[["X-A", "line\r\nX-B: smuggled"]], /cannot be sent/],
    [[["X-A", "1"], ["x-a", "2"]], /listed twice/],
    [Array.from({ length: MAX_HEADERS + 1 }, (_, i) => [`X-${i}`, "v"]), /At most/],
  ] as const) {
    assert.match(instanceHeaders(rows as unknown as [string, string][]).error ?? "", problem);
  }
});

test("a paired request sends the token and headers without cookies; a preset one rides the cookie", () => {
  const paired = { url: "https://tracker.example", token: TOKEN, headers: { "X-Proxy-Key": "k" } };
  assert.deepEqual(requestInit(paired, { method: "POST", headers: { "content-type": "application/json" } }), {
    method: "POST", credentials: "omit",
    headers: { "X-Proxy-Key": "k", "content-type": "application/json", authorization: `Bearer ${TOKEN}` },
  });
  assert.deepEqual(requestInit({ url: "https://tracker.example", token: null, headers: {} }, { method: "GET" }), { method: "GET", credentials: "include" });
  assert.deepEqual(refusal(paired), { reconnect: "https://tracker.example/extension" });
  assert.deepEqual(refusal({ ...paired, token: null }), { signin: "https://tracker.example" });
});

test("a stored connection that does not validate is no connection", () => {
  assert.equal(connection({ url: "https://tracker.example", token: "bad token" }), null);
  assert.equal(connection({ url: "javascript:alert(1)", token: TOKEN }), null);
  assert.equal(connection({ url: "https://tracker.example", token: TOKEN, headers: { Authorization: "x" } }), null);
  assert.deepEqual(connection({ url: "https://tracker.example/", token: TOKEN }), { url: "https://tracker.example", token: TOKEN, headers: {}, api: WEB_APP_API });
});

test("a preset applies until the person pairs; pairing wins, and forgetting returns to the preset", async () => {
  const storage = memory();
  const store = new InstanceStore(storage, "https://preset.example/app/");
  assert.deepEqual(await store.current(), { url: "https://preset.example/app", token: null, headers: {}, api: WEB_APP_API });
  assert.equal(await store.paired(), null);
  const previous = await store.pair({ url: "https://tracker.example/", token: TOKEN, headers: { "X-Proxy-Key": "k" }, api: DIRECT_API });
  assert.equal(previous?.url, "https://preset.example/app");
  assert.deepEqual(await store.current(), { url: "https://tracker.example", token: TOKEN, headers: { "X-Proxy-Key": "k" }, api: DIRECT_API });
  await assert.rejects(store.pair({ url: "https://tracker.example", token: null }), /not a pairing/);
  await store.forget();
  assert.equal((await store.current())?.url, "https://preset.example/app");
});

test("a pairing keeps the API root it answered at, and one stored before roots were recorded is the web app's", async () => {
  const storage = memory();
  await new InstanceStore(storage, "").pair({ url: "http://192.168.1.20:8611", token: TOKEN, api: DIRECT_API });
  assert.equal((await new InstanceStore(storage, "").current())?.api, DIRECT_API);
  storage.data[INSTANCE_KEY] = { url: "https://tracker.example", token: TOKEN, headers: {}, pairedAt: 1 };
  const earlier = await new InstanceStore(storage, "").current();
  assert.equal(apiRoot(earlier!), "https://tracker.example/api/v1/");
  assert.equal(extensionRoute(earlier!, "config"), "https://tracker.example/api/v1/extension/config");
});

test("with no preset and no pairing there is no instance, and a corrupt entry is none", async () => {
  const storage = memory();
  assert.equal(await new InstanceStore(storage, "").current(), null);
  storage.data[INSTANCE_KEY] = { url: "javascript:alert(1)", token: TOKEN };
  assert.equal(await new InstanceStore(storage, "").current(), null);
  assert.equal((await new InstanceStore(storage, "https://preset.example").current())?.url, "https://preset.example");
});
