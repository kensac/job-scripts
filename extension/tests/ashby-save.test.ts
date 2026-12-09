import { test } from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";
import { observeAshbySaves } from "../runtime/ashby-save-events";
import { AshbySaves } from "../adapters/ashby-save";
import { Operation } from "../runtime/operation";

function setup() {
  const window = new Window({ url: "https://jobs.ashbyhq.com/example/application" });
  for (const key of ["window", "document", "location", "CustomEvent", "Event"]) {
    Object.defineProperty(globalThis, key, { configurable: true, value: Reflect.get(window, key) });
  }
  const operation = new Operation(() => window.location.href, () => {});
  operation.start();
  const write = (path = "name", value = "Example Person") => window.fetch("/api/non-user-graphql?op=ApiSetFormValue", {
    method: "POST", body: JSON.stringify({ operationName: "ApiSetFormValue", variables: { path, value } }),
  });
  return { window, operation, write, saves: new AshbySaves(operation) };
}

test("a field's save is confirmed by its receipt, not its visible value", async () => {
  const { window, operation, write, saves } = setup();
  let respond: (response: Awaited<ReturnType<typeof window.fetch>>) => void = () => {};
  window.fetch = (() => new Promise(resolve => { respond = resolve; })) as typeof window.fetch;
  observeAshbySaves();
  assert.equal(await saves.save("name", "name", async () => { void write(); return true; }), true);
  let settled = false;
  const settling = saves.settle().then(result => { settled = true; return result; });
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(settled, false);
  respond(window.Response.json({ data: { setFormValue: { id: "form" } } }));
  assert.deepEqual(await settling, []);
  operation.finish();
  await window.happyDOM.close();
});

test("saves of different fields overlap, and each receipt is collected", async () => {
  const { window, operation, write, saves } = setup();
  const responders: ((response: Awaited<ReturnType<typeof window.fetch>>) => void)[] = [];
  window.fetch = (() => new Promise(resolve => { responders.push(resolve); })) as typeof window.fetch;
  observeAshbySaves();
  await saves.save("name", "name", async () => { void write("name"); return true; });
  await saves.save("email", "email", async () => { void write("email"); return true; });
  assert.equal(responders.length, 2);
  const settling = saves.settle();
  // Answered out of order, the second refused.
  responders[1]!(window.Response.json({ errors: [{ message: "Save refused" }] }));
  responders[0]!(window.Response.json({ data: { setFormValue: { id: "form" } } }));
  const unconfirmed = await settling;
  assert.deepEqual(unconfirmed.map(u => u.key), ["email"]);
  assert.match(unconfirmed[0]!.error, /did not confirm/);
  operation.finish();
  await window.happyDOM.close();
});

test("a second save of one field waits for the first one's receipt", async () => {
  const { window, operation, write, saves } = setup();
  const responders: ((response: Awaited<ReturnType<typeof window.fetch>>) => void)[] = [];
  window.fetch = (() => new Promise(resolve => { responders.push(resolve); })) as typeof window.fetch;
  observeAshbySaves();
  await saves.save("name", "name", async () => { void write("name", "First"); return true; });
  const second = saves.save("name", "name", async () => { void write("name", "Second"); return true; });
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(responders.length, 1);
  responders[0]!(window.Response.json({ data: { setFormValue: { id: "form" } } }));
  assert.equal(await second, true);
  assert.equal(responders.length, 2);
  responders[1]!(window.Response.json({ data: { setFormValue: { id: "form" } } }));
  assert.deepEqual(await saves.settle(), []);
  operation.finish();
  await window.happyDOM.close();
});

test("an uploaded file's save is the one that confirms it", async () => {
  const { window, operation, saves } = setup();
  window.fetch = async () => window.Response.json({ data: { setFormValueToFile: { id: "form" } } });
  observeAshbySaves();
  await saves.save("resume", "_systemfield_resume", async () => {
    void window.fetch("/api/non-user-graphql?op=ApiSetFormValueToFile", {
      method: "POST", body: JSON.stringify({ operationName: "ApiSetFormValueToFile", variables: { path: "_systemfield_resume", fileHandle: "h" } }),
    });
    return true;
  });
  assert.deepEqual(await saves.settle(), []);
  operation.finish();
  await window.happyDOM.close();
});

for (const body of [{ errors: [{ message: "Save refused" }] }, { data: { setFormValue: null } }]) {
  test(`a successful HTTP response with no saved field is not completion: ${JSON.stringify(body)}`, async () => {
    const { window, operation, write, saves } = setup();
    window.fetch = async () => window.Response.json(body);
    observeAshbySaves();
    await saves.save("name", "name", async () => { void write(); return true; });
    const [unconfirmed] = await saves.settle();
    assert.match(unconfirmed!.error, /did not confirm/);
    operation.finish();
    await window.happyDOM.close();
  });
}

test("missing observation requires reload before writing any field", async () => {
  const { window, operation, saves } = setup();
  let written = false;
  await assert.rejects(saves.save("name", "name", async () => { written = true; return true; }), /Reload/);
  assert.equal(written, false);
  operation.finish();
  await window.happyDOM.close();
});

test("stop interrupts waiting for a field save without retrying it", async () => {
  const { window, operation, write, saves } = setup();
  let requests = 0;
  window.fetch = (() => { requests++; return new Promise(() => {}); }) as typeof window.fetch;
  observeAshbySaves();
  await saves.save("name", "name", async () => { void write(); return true; });
  const saving = saves.settle();
  operation.stop();
  await assert.rejects(saving, { name: "AbortError" });
  assert.equal(requests, 1);
  operation.finish();
  await window.happyDOM.close();
});
