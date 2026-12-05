import assert from "node:assert/strict";
import { test } from "node:test";

import { createApiClient, type ClientOptions, type Schema } from "../src/index.ts";

/** A client whose fetch records each request and answers `{ok: true}`. */
function recording(options: Omit<ClientOptions, "fetch">) {
  const sent: Request[] = [];
  const client = createApiClient({
    ...options,
    fetch: async (input) => {
      sent.push(input as Request);
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    },
  });
  return { client, sent };
}

test("a path resolves under the base URL, with or without a trailing slash", async () => {
  for (const baseUrl of ["https://tracker.example/api", "https://tracker.example/api/"]) {
    const { client, sent } = recording({ baseUrl });
    await client.GET("/v1/tasks/{task_id}", { params: { path: { task_id: 7 } } });
    assert.equal(sent[0].url, "https://tracker.example/api/v1/tasks/7");
  }
});

test("cookie credentials send the browser's cookies and no Authorization", async () => {
  const { client, sent } = recording({ baseUrl: "https://tracker.example/api" });
  await client.GET("/healthz");
  assert.equal(sent[0].credentials, "include");
  assert.equal(sent[0].headers.get("authorization"), null);
});

test("a bearer token is read on every request and never sends cookies", async () => {
  let token = "jt_first";
  const { client, sent } = recording({
    baseUrl: "https://tracker.example/api",
    credentials: { kind: "bearer", token: async () => token },
  });
  await client.GET("/healthz");
  token = "jt_second";
  await client.GET("/healthz");
  assert.deepEqual(
    sent.map((r) => r.headers.get("authorization")),
    ["Bearer jt_first", "Bearer jt_second"],
  );
  assert.ok(sent.every((r) => r.credentials === "omit"));
});

test("custom headers ride on every request alongside the token", async () => {
  const { client, sent } = recording({
    baseUrl: "https://tracker.example/api",
    credentials: { kind: "bearer", token: "jt_token" },
    headers: () => ({ "CF-Access-Client-Id": "id.access" }),
  });
  await client.POST("/v1/user/filters/{filter_id}/run", { params: { path: { filter_id: 3 } } });
  assert.equal(sent[0].headers.get("cf-access-client-id"), "id.access");
  assert.equal(sent[0].headers.get("authorization"), "Bearer jt_token");
});

test("headers may not name Authorization, which credentials own", async () => {
  assert.throws(
    () => createApiClient({ baseUrl: "/api", headers: { authorization: "Basic x" } }),
    /credentials/,
  );
  const { client } = recording({ baseUrl: "https://tracker.example/api", headers: () => ({ Authorization: "x" }) });
  await assert.rejects(client.GET("/healthz"), /credentials/);
});

test("a call's own header wins over the client-wide one", async () => {
  const { client, sent } = recording({
    baseUrl: "https://tracker.example/api",
    headers: () => ({ "X-CSRF-Token": "stale" }),
  });
  await client.POST("/v1/user/filters/{filter_id}/run", {
    params: { path: { filter_id: 3 } },
    headers: { "X-CSRF-Token": "fresh" },
  });
  assert.equal(sent[0].headers.get("x-csrf-token"), "fresh");
});

test("one call cannot change who the request is", async () => {
  const { client, sent } = recording({
    baseUrl: "https://tracker.example/api",
    credentials: { kind: "bearer", token: "jt_token" },
  });
  await client.POST("/v1/user/filters/{filter_id}/run", {
    params: { path: { filter_id: 3 } },
    credentials: "include",
  });
  assert.equal(sent[0].credentials, "omit");
  assert.equal(sent[0].headers.get("authorization"), "Bearer jt_token");
  await assert.rejects(
    client.GET("/healthz", { headers: { Authorization: "Bearer someone-else" } }),
    /credentials/,
  );
});

test("none sends neither cookies nor a token", async () => {
  const { client, sent } = recording({ baseUrl: "https://tracker.example/api", credentials: { kind: "none" } });
  await client.GET("/healthz");
  assert.equal(sent[0].credentials, "omit");
  assert.equal(sent[0].headers.get("authorization"), null);
});

test("the response is typed by the contract", async () => {
  const { client } = recording({ baseUrl: "https://tracker.example/api" });
  const { data } = await client.GET("/healthz");
  const ok: Schema<"Ok"> | undefined = data;
  assert.deepEqual(ok, { ok: true });
  // A path the contract does not declare is a compile error, not a 404.
  // @ts-expect-error
  void client.GET("/v1/no-such-route");
});
