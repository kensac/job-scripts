import { test } from "node:test";
import assert from "node:assert/strict";

import { call, callRecorded, isApiCall, UNCONNECTED } from "../background/api.js";

const PAIRED = { url: "https://tracker.example/app", token: "aaaaaaaaaaaaaaaaaaaaaaaa", headers: { "CF-Access-Client-Id": "id.access" } };
const TOKEN_B = "bbbbbbbbbbbbbbbbbbbbbbbb";
const PRESET = { url: "https://tracker.example/app", token: null, headers: {} };
const asked: { url: string; init: RequestInit }[] = [];
const answer = (response: Response | (Partial<Response> & { headers: Headers }), conn: typeof PAIRED | typeof PRESET = PAIRED) => {
  globalThis.fetch = (async (url: string, init: RequestInit) => { asked.push({ url, init }); return response; }) as typeof fetch;
  return call({ path: "user/apply/context", body: undefined }, conn) as Promise<Record<string, unknown>>;
};
const json = (body: string, status: number) => new Response(body, { status, headers: { "content-type": "application/json" } });

test("a paired request carries the token and the instance's headers, and never the browser's cookies", async () => {
  const got = await answer(json('{"profile":{}}', 200));
  assert.deepEqual(got, { ok: true, status: 200, json: { profile: {} } });
  const { url, init } = asked.at(-1)!;
  assert.equal(url, "https://tracker.example/app/api/v1/user/apply/context");
  assert.equal(init.credentials, "omit");
  assert.deepEqual(init.headers, { "CF-Access-Client-Id": "id.access", authorization: "Bearer aaaaaaaaaaaaaaaaaaaaaaaa" });
});

test("a refused token asks to reconnect on the setup page, never to sign in", async () => {
  const got = await answer(json('{"error":{"code":"UNAUTHENTICATED"}}', 401));
  assert.equal(got.reconnect, "https://tracker.example/app/extension");
  assert.equal(got.signin, undefined);
  const redirected = await answer({ type: "opaqueredirect", status: 0, headers: new Headers() });
  assert.equal(redirected.reconnect, "https://tracker.example/app/extension");
});

test("a preset install that never paired keeps riding the site's session", async () => {
  await answer(json("{}", 200), PRESET);
  const { init } = asked.at(-1)!;
  assert.equal(init.credentials, "include");
  assert.equal(new Headers(init.headers).get("authorization"), null);
  const redirected = await answer({ type: "opaqueredirect", status: 0, headers: new Headers() }, PRESET);
  assert.equal(redirected.signin, "https://tracker.example/app");
  assert.equal(redirected.reconnect, undefined);
});

test("an outage that is not JSON is an error, not a reconnect", async () => {
  // Starlette's unhandled-error reply, and an edge deny the proxy labels text/plain.
  for (const [body, status] of [["Internal Server Error", 500], ["", 502]] as const) {
    const got = await answer(new Response(body, { status, headers: { "content-type": "text/plain; charset=utf-8" } }));
    assert.equal(got.ok, false);
    assert.equal(got.status, status);
    assert.equal(got.reconnect, undefined);
  }
  assert.deepEqual(await answer(json('{"detail":"boom"}', 503)), { ok: false, status: 503, json: { detail: "boom" } });
});

test("with no instance nothing is sent and the answer says unconnected", async () => {
  let sent = 0;
  globalThis.fetch = (async () => { sent += 1; return new Response("{}"); }) as typeof fetch;
  assert.deepEqual(await call({ path: "user/apply/context" }, null), UNCONNECTED);
  assert.equal(sent, 0);
});

test("recorded work goes to its own instance with that instance's connection now, or asks to reconnect there", async () => {
  const sent: RequestInit[] = [];
  globalThis.fetch = (async (_url: string, init: RequestInit) => { sent.push(init); return json("{}", 200); }) as typeof fetch;
  // Re-paired with a new token since the work was recorded: the new token is used.
  const repaired = { ...PAIRED, token: "cccccccccccccccccccccccc" };
  assert.equal((await callRecorded({ path: "user/apply/fills/1/submitted" }, PAIRED.url, repaired)).ok, true);
  assert.equal(new Headers(sent.at(-1)!.headers).get("authorization"), "Bearer cccccccccccccccccccccccc");
  // Paired with another instance since: nothing is sent, and the person is sent to reconnect the right one.
  const elsewhere = await callRecorded({ path: "user/apply/fills/1/submitted" }, PAIRED.url, { url: "https://other.example", token: TOKEN_B, headers: {} });
  assert.deepEqual(elsewhere, { ok: false, status: 0, reconnect: "https://tracker.example/app/extension" });
  assert.equal(sent.length, 1);
});

test("only a message naming a path and no kind is an API call", () => {
  assert.equal(isApiCall({ path: "user/settings", method: "GET" }), true);
  // A content script of a newer build asking an older worker something it
  // does not route reached the instance as GET <root>undefined (2026-12-05).
  assert.equal(isApiCall({ kind: "reader-detected", name: "avature" }), false);
  assert.equal(isApiCall({ kind: "build" }), false);
  assert.equal(isApiCall({ kind: "x", path: "user/settings" }), false);
  assert.equal(isApiCall(null), false);
});

test("a token refused by an API paired directly asks to pair again on the options page", async () => {
  globalThis.fetch = (async () => json('{"detail":{"code":"UNAUTHORIZED"}}', 401)) as typeof fetch;
  const got = await call({ path: "user/apply/context" }, { ...PAIRED, url: "http://192.168.1.5:8000", api: "/v1/" }) as Record<string, unknown>;
  assert.equal(got.reconnect, "options.html");
  assert.equal(got.signin, undefined);
});
