import { test } from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import { bridgeSetupPage, EXTENSION_SOURCE, PAGE_SOURCE } from "../runtime/instance-bridge";

function setupPage(url: string, meta: string | null) {
  const dom = new JSDOM(`<head>${meta === null ? "" : `<meta name="job-tracker-instance" content="${meta}">`}</head><body></body>`, { url });
  const win = dom.window as unknown as Window;
  const posted: Record<string, unknown>[] = [];
  win.postMessage = ((data: Record<string, unknown>, origin: string) => { assert.equal(origin, win.location.origin); posted.push(data); }) as Window["postMessage"];
  const sent: Record<string, unknown>[] = [];
  let replies: Record<string, unknown> = { ok: true, version: "0.6.0", connected: true, paired: true, signedIn: false };
  let changed: ((paired?: { outcome: "paired" | "declined" }) => void) | null = null;
  const stop = bridgeSetupPage({
    doc: win.document,
    win,
    send: async (message) => { sent.push(message as Record<string, unknown>); const { action, token } = message as { action: string; token?: string }; return action === "pair" ? (token ? { ok: true } : { ok: false, error: "not an access token" }) : replies; },
    onChanged: (callback) => { changed = callback; return () => { changed = null; }; },
  });
  const fromPage = (data: unknown, origin = win.location.origin, source: unknown = win) =>
    win.dispatchEvent(new dom.window.MessageEvent("message", { data, origin, source: source as never }));
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
  return { stop, posted, sent, fromPage, settle, set reply(r: Record<string, unknown>) { replies = r; }, changed: (paired?: { outcome: "paired" | "declined" }) => changed?.(paired) };
}

test("a page without the meta tag, or naming another origin, gets no bridge at all", () => {
  assert.equal(setupPage("https://shop.example/", null).stop, null);
  assert.equal(setupPage("https://evil.example/setup", "https://tracker.example").stop, null);
  assert.equal(setupPage("https://tracker.example/setup", "/relative").stop, null);
});

test("a setup page hears the status at once and whenever it asks or the connection changes", async () => {
  const page = setupPage("https://tracker.example/app/extension", "https://tracker.example/app");
  assert.ok(page.stop);
  await page.settle();
  assert.deepEqual(page.sent, [{ kind: "instance", action: "status", url: "https://tracker.example/app" }]);
  assert.deepEqual(page.posted, [{ source: EXTENSION_SOURCE, type: "status", installed: true, version: "0.6.0", connected: true, paired: true, signedIn: false }]);
  page.reply = { ok: true, version: "0.6.0", connected: true, paired: true, signedIn: true };
  page.fromPage({ source: PAGE_SOURCE, type: "status" });
  await page.settle();
  assert.equal(page.posted.at(-1)!.signedIn, true);
  page.changed();
  await page.settle();
  assert.equal(page.posted.length, 3);
});

test("Pair passes the page's token on; foreign frames, origins and unrelated messages are ignored", async () => {
  const page = setupPage("https://tracker.example/extension", "https://tracker.example");
  await page.settle();
  const pair = { source: PAGE_SOURCE, type: "pair", token: "aaaaaaaaaaaaaaaaaaaaaaaa" };
  page.fromPage(pair, "https://evil.example");
  page.fromPage(pair, undefined, null);
  page.fromPage({ source: EXTENSION_SOURCE, type: "status" });
  page.fromPage("pair");
  await page.settle();
  assert.equal(page.sent.length, 1);
  page.fromPage(pair);
  await page.settle();
  assert.deepEqual(page.sent.at(-1), { kind: "instance", action: "pair", url: "https://tracker.example", token: "aaaaaaaaaaaaaaaaaaaaaaaa" });
  assert.deepEqual(page.posted.at(-1), { source: EXTENSION_SOURCE, type: "pair", outcome: "opened" });
  page.fromPage({ source: PAGE_SOURCE, type: "pair" });
  await page.settle();
  assert.deepEqual(page.posted.at(-1), { source: EXTENSION_SOURCE, type: "pair", outcome: "refused", error: "not an access token" });
});

test("how a pairing ended reaches the page, followed by the new status", async () => {
  const page = setupPage("https://tracker.example/extension", "https://tracker.example");
  await page.settle();
  page.changed({ outcome: "declined" });
  await page.settle();
  assert.deepEqual(page.posted.at(-2), { source: EXTENSION_SOURCE, type: "pair", outcome: "declined" });
  assert.equal(page.posted.at(-1)!.type, "status");
});

test("an extension that cannot answer still says it is installed, and not connected", async () => {
  const page = setupPage("https://tracker.example/setup", "https://tracker.example");
  page.reply = { ok: false, stale: true, error: "extension reloaded; reload this page" };
  page.fromPage({ source: PAGE_SOURCE, type: "status" });
  await page.settle();
  assert.deepEqual(page.posted.at(-1), { source: EXTENSION_SOURCE, type: "status", installed: true, version: null, connected: false, paired: false, signedIn: null, error: "extension reloaded; reload this page" });
  page.stop!();
  page.fromPage({ source: PAGE_SOURCE, type: "pair", token: "aaaaaaaaaaaaaaaaaaaaaaaa" });
  await page.settle();
  assert.equal(page.sent.filter((m) => m.action === "pair").length, 0);
});
