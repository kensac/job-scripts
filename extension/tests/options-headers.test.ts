import { test } from "node:test";
import assert from "node:assert/strict";
import { act, createElement } from "react";
import { jsdomPage } from "./jsdom-page";

// The headers an authenticating proxy needs are secrets for one origin.
// Pairing by hand with another address must not carry the current
// connection's to it.

const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

async function options(sent: Array<Record<string, unknown>>) {
  const page = jsdomPage("chrome-extension://x/options.html", '<!doctype html><html><body><div id="root"></div></body></html>');
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true, HTMLFormElement: page.window.HTMLFormElement, HTMLButtonElement: page.window.HTMLButtonElement, SubmitEvent: page.window.SubmitEvent });
  const { mountOptions } = await import("../ui/options");
  const bridge = {
    params: { pairing: null },
    send: async (message: Record<string, unknown>) => {
      sent.push(message);
      if (message.action === "get") return { ok: true, url: "https://a.example", paired: true, api: "/api/v1/", headers: { "CF-Access-Client-Secret": "for-a" } };
      if (message.action === "forget") return { ok: false, error: "The extension did not answer." };
      return { ok: true };
    },
    requestPermission: async () => true,
    openTab: () => {},
    close: () => {},
    theme: async () => null,
  };
  await act(async () => mountOptions(page.document.getElementById("root")!, bridge));
  await tick();
  return page;
}

function type(page: ReturnType<typeof jsdomPage>, id: string, value: string) {
  const input = page.document.getElementById(id) as HTMLInputElement;
  Object.getOwnPropertyDescriptor(page.window.HTMLInputElement.prototype, "value")!.set!.call(input, value);
  input.dispatchEvent(new page.window.Event("input", { bubbles: true }));
}

async function pair(page: ReturnType<typeof jsdomPage>, address: string) {
  await act(async () => {
    type(page, "jt-instance-url", address);
    type(page, "jt-instance-token", "jt_" + "x".repeat(40));
  });
  await act(async () => (page.document.querySelector("form.connect-form") as HTMLFormElement).requestSubmit());
  await tick();
}

test("pairing another address sends none of the current connection's headers", async () => {
  const sent: Array<Record<string, unknown>> = [];
  const page = await options(sent);
  await pair(page, "https://b.example");
  const connect = sent.find((m) => m.action === "connect");
  assert.ok(connect, "paired");
  assert.equal(connect.url, "https://b.example");
  assert.deepEqual(connect.headers, {});
  page.close();
});

test("pairing the same address again keeps its headers", async () => {
  const sent: Array<Record<string, unknown>> = [];
  const page = await options(sent);
  await pair(page, "https://a.example");
  const connect = sent.find((m) => m.action === "connect");
  assert.ok(connect, "paired");
  assert.deepEqual(connect.headers, { "CF-Access-Client-Secret": "for-a" });
  page.close();
});

test("a disconnect the extension refused is said, not reported as done", async () => {
  const page = await options([]);
  const disconnect = [...page.document.querySelectorAll("button")].find((b) => b.textContent === "Disconnect")!;
  await act(async () => disconnect.click());
  await tick();
  assert.equal(page.document.querySelector("[role=alert]")?.textContent, "The extension did not answer.");
  assert.doesNotMatch(page.document.body.textContent!, /Disconnected/);
  page.close();
});
