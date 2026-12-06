import { API_ROOTS, bridgedByManifest, connection, instanceHeaders, instanceUrl, originPattern, validToken } from "./instance.js";

// Pairing the extension with a Job Tracker.
//
// The instance's setup page (`<url>/extension`, in the web app, where the
// person is signed in) carries `<meta name="job-tracker-instance">` naming its
// own URL. The bridge content script (runtime/instance-bridge.ts) runs there,
// tells the page whether the extension is installed, paired with it and
// accepted by it, and passes on its Pair request: a personal access token the
// page created for this browser. The request never pairs by itself. Any site
// can carry the meta tag and hand over a token for a server of its choosing,
// and an extension pointed there would send it the person's profile and every
// form they fill. So the token is held for this one request only, in session
// storage, and the extension's own page (options.html) asks the person to
// confirm the host. Their click there pairs; closing the window or Cancel
// declines, and the setup page is told so it can revoke the token.
//
// The same page takes a URL and a pasted token, for an instance whose setup
// page the bridge cannot reach, and the custom headers an instance behind an
// authenticating proxy needs. It never asks for a password.
//
// Before storing anything, pairing asks the instance whether it accepts the
// token, and so learns where it serves the API: the web app's `/api/v1/`,
// or `/v1/` on an API the person pointed at directly (instance.js).
//
// Host permission for the instance's host is requested by that page at
// runtime (the click is the gesture Chrome needs), and checked here before
// anything is stored. A host the manifest's bridge patterns do not cover
// gets the bridge registered for it alone, so its setup page sees the pairing.

export const BRIDGE_ID = "instance-bridge";
export const BRIDGE_SCRIPT = "content-scripts/instance-bridge.js";
export const PAIRING_PAGE = "options.html";
const PENDING = "pairing:";
const PAIR_INTERVAL_MS = 5000;

/**
 * deps: instances (InstanceStore), call(message, connection), session
 * (chrome.storage.session-shaped), permissions, scripting, tabs, windows
 * (chrome.*-shaped), extensionUrl (the extension's own origin with a trailing
 * slash), version, newId(), now(), and two hooks run around a switch:
 * beforeSwitch(previous) and afterSwitch(next).
 */
export function createConnection(deps) {
  const fromExtension = (sender) => typeof sender.url === "string" && sender.url.startsWith(deps.extensionUrl);

  // The instance a setup page names, accepted only from the bridge in that
  // page's top frame and only when the page is served by that instance.
  function pageInstance(msg, sender) {
    if (!sender.tab || !Number.isInteger(sender.tab.id) || sender.frameId !== 0) return null;
    const url = instanceUrl(msg.url);
    if (!url || typeof sender.url !== "string") return null;
    try {
      return new URL(sender.url).origin === new URL(url).origin ? url : null;
    } catch (_) {
      return null;
    }
  }

  // The instance's answer to the token probe, or null when there was none:
  // unreachable, a DNS failure, or a header value fetch would not send.
  async function probe(conn) {
    try {
      return await deps.call({ path: "user/settings" }, conn);
    } catch (_) {
      return null;
    }
  }

  // Whether an answer accepts the connection: true, false when it refused
  // it, null when it could not say (unreachable, an outage).
  const verdict = (res) => (!res ? null : res.ok ? true : res.reconnect || res.signin ? false : null);

  const accepted = async (conn) => verdict(await probe(conn));

  // Where the instance serves its API, and whether it accepts the token
  // there. The web app's root is tried first; a 404 there means nothing is
  // routed at that path, as on an API served directly, so the API's own root
  // is tried next. Any other answer settles it at the root that gave it.
  async function locate(conn) {
    for (const api of API_ROOTS) {
      const res = await probe({ ...conn, api });
      if (res?.status !== 404) return { api, verdict: verdict(res) };
    }
    return { api: null, verdict: null };
  }

  async function status(url) {
    const current = await deps.instances.current();
    const connected = current?.url === url;
    return {
      ok: true,
      installed: true,
      version: deps.version,
      connected,
      paired: connected && !!current.token,
      signedIn: connected ? await accepted(current) : null,
    };
  }

  const tell = (tabId, outcome, error) =>
    deps.tabs.sendMessage(tabId, { kind: "instance-paired", outcome, ...(error ? { error } : {}) }, { frameId: 0 }).catch(() => {});

  async function requestPairing(url, token, tabId) {
    if (!validToken(token)) return { ok: false, error: "not an access token" };
    // One request per tab: a page asking again replaces its earlier window
    // rather than stacking them, and not more often than PAIR_INTERVAL_MS, so
    // no page can keep a window stealing focus.
    const all = await deps.session.get(null);
    for (const [key, earlier] of Object.entries(all || {})) {
      if (!key.startsWith(PENDING) || earlier?.tabId !== tabId) continue;
      if (deps.now() - (earlier.at || 0) < PAIR_INTERVAL_MS) return { ok: false, error: "a pairing request is already open" };
      await deps.session.remove(key);
      if (Number.isInteger(earlier.windowId)) await deps.windows.remove(earlier.windowId).catch(() => {});
    }
    const id = deps.newId();
    const query = new URLSearchParams({ pairing: id });
    const pending = { url, token, tabId, windowId: null, at: deps.now() };
    // Stored before the window opens, which reads it as soon as it loads.
    await deps.session.set({ [PENDING + id]: pending });
    const win = await deps.windows.create({ url: `${deps.extensionUrl}${PAIRING_PAGE}?${query}`, type: "popup", width: 480, height: 680, focused: true });
    await deps.session.set({ [PENDING + id]: { ...pending, windowId: win?.id ?? null } });
    return { ok: true };
  }

  async function takePending(id) {
    if (typeof id !== "string" || !id) return null;
    const key = PENDING + id;
    const pending = (await deps.session.get(key))[key];
    if (pending) await deps.session.remove(key);
    return pending || null;
  }

  async function registerBridge(url) {
    const existing = await deps.scripting.getRegisteredContentScripts({ ids: [BRIDGE_ID] });
    if (existing.length) await deps.scripting.unregisterContentScripts({ ids: [BRIDGE_ID] });
    if (!url || bridgedByManifest(url)) return;
    await deps.scripting.registerContentScripts([{ id: BRIDGE_ID, matches: [originPattern(url)], js: [BRIDGE_SCRIPT], runAt: "document_idle" }]);
  }

  // Open setup pages of the old and new instance repaint their status.
  async function notify(urls) {
    const patterns = [...new Set(urls.filter(Boolean).map(originPattern))];
    if (!patterns.length) return;
    const tabs = await deps.tabs.query({ url: patterns });
    await Promise.all(tabs.map((tab) => deps.tabs.sendMessage(tab.id, { kind: "instance-changed" }, { frameId: 0 }).catch(() => {})));
  }

  // Check, then store, a connection the person chose.
  async function pair(raw) {
    const conn = connection(raw);
    if (!conn || !conn.token) return { ok: false, error: "Enter the instance's address and an access token created there." };
    const host = new URL(conn.url).host;
    if (!(await deps.permissions.contains({ origins: [originPattern(conn.url)] }))) {
      return { ok: false, error: `Chrome has not allowed the extension to reach ${host}.` };
    }
    const found = await locate(conn);
    if (found.verdict === false) return { ok: false, error: `${host} refused this access token. Create a new one on its Set up the extension page.` };
    if (found.verdict === null) return { ok: false, error: `Could not reach Job Tracker at ${conn.url}. Check the address and any headers it needs.` };
    const paired = { ...conn, api: found.api };
    const previous = await deps.instances.current();
    await deps.beforeSwitch(previous);
    await deps.instances.pair(paired);
    await registerBridge(conn.url);
    await deps.afterSwitch(paired);
    await notify([previous?.url, conn.url]).catch(() => {});
    return { ok: true, url: conn.url };
  }

  async function confirm({ id, headers }) {
    const pending = await takePending(id);
    if (!pending) return { ok: false, error: "This request has expired. Choose Pair again on the setup page." };
    const extra = instanceHeaders(headers);
    if (extra.error) {
      await deps.session.set({ [PENDING + id]: pending });
      return { ok: false, error: extra.error };
    }
    let res;
    try {
      res = await pair({ url: pending.url, token: pending.token, headers: extra.headers });
    } catch (error) {
      res = { ok: false, error: `Could not pair: ${String(error)}` };
    }
    if (!res.ok) {
      // Kept, so the person can fix a header or grant the host and try again;
      // unless the window was closed meanwhile, which is a Cancel.
      const open = Number.isInteger(pending.windowId) ? await deps.windows.get(pending.windowId).then(() => true, () => false) : true;
      if (open) await deps.session.set({ [PENDING + id]: pending });
      else await tell(pending.tabId, "declined");
      return res;
    }
    await tell(pending.tabId, "paired");
    await deps.tabs.update(pending.tabId, { active: true }).catch(() => {});
    return res;
  }

  async function decline(id) {
    const pending = await takePending(id);
    if (pending) await tell(pending.tabId, "declined");
    return { ok: true };
  }

  async function forget() {
    const previous = await deps.instances.current();
    await deps.beforeSwitch(previous);
    await deps.instances.forget();
    const next = await deps.instances.current();
    await registerBridge(null);
    await deps.afterSwitch(next);
    await notify([previous?.url, next?.url]).catch(() => {});
    return { ok: true };
  }

  /**
   * One {kind: "instance"} message.
   * @returns {Promise<{ok: boolean, error?: string, [key: string]: any}>}
   */
  async function handle(msg, sender) {
    if (msg.action === "status" || msg.action === "pair") {
      const url = pageInstance(msg, sender);
      if (!url) return { ok: false, error: "not a setup page of its own origin" };
      return msg.action === "status" ? status(url) : requestPairing(url, msg.token, sender.tab.id);
    }
    // Reading and changing the connection is for the extension's own pages.
    if (!fromExtension(sender)) return { ok: false, error: "not an extension page" };
    if (msg.action === "get") {
      const current = await deps.instances.current();
      return { ok: true, url: current?.url ?? null, paired: !!current?.token, headers: current?.headers ?? {}, api: current?.api ?? null, preset: deps.instances.preset?.url ?? null };
    }
    if (msg.action === "pending") {
      const key = PENDING + msg.id;
      const pending = typeof msg.id === "string" ? (await deps.session.get(key))[key] : null;
      return pending ? { ok: true, url: pending.url } : { ok: false, error: "This request has expired. Choose Pair again on the setup page." };
    }
    if (msg.action === "confirm") return confirm(msg);
    if (msg.action === "decline") return decline(msg.id);
    if (msg.action === "connect") {
      const extra = instanceHeaders(msg.headers);
      return extra.error ? { ok: false, error: extra.error } : pair({ url: msg.url, token: msg.token, headers: extra.headers });
    }
    if (msg.action === "forget") return forget();
    return { ok: false, error: "unknown instance action" };
  }

  // A confirmation window closed without an answer is a Cancel.
  async function windowClosed(windowId) {
    const all = await deps.session.get(null);
    for (const [key, pending] of Object.entries(all || {})) {
      if (key.startsWith(PENDING) && pending?.windowId === windowId) await decline(key.slice(PENDING.length));
    }
  }

  return { handle, windowClosed };
}
