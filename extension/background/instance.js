// Which Job Tracker this extension talks to, and how it proves who it is.
//
// One build works with any instance. A connection is the instance's public
// URL (the web app's origin and base path), a personal access token the
// person created on that instance for this browser, and any extra headers
// the instance needs in front of it (an authenticating proxy, Cloudflare
// Access). It is kept in local storage once the person pairs. Every request
// then carries `Authorization: Bearer <token>` and those headers and never
// the browser's cookies, so it does not depend on being signed in to the
// site in this browser profile, and the person can revoke it on the instance.
//
// A build may preset an instance URL (JT_INSTANCE_URL at build time). Until
// the person pairs, such an install keeps the path installs had before
// pairing existed: it rides the site's session cookie. Pairing replaces it.
// With neither, the extension is unconnected and calls nowhere.
//
// Every route hangs off the URL. The API mounts every route under `/v1`, and
// an instance serves it at one of two roots. The web app serves it from its
// own origin, `<url>/api/<path>` forwarding unchanged to the API's `/<path>`
// (web/app/api/[...path]/route.ts), so there the API is `<url>/api/v1/`. A
// self-hoster may instead point the extension at the API itself (no web
// service, or the API on its own port), where it is `<url>/v1/`. Pairing
// finds which one answers and stores it with the connection; a connection
// stored without one is the web app's, as every pairing was before. The
// public feature switches and form tables are the extension routes under
// that root. The setup page, where a person pairs and where a revoked token
// sends them, is the web app's `<url>/extension`; an API addressed directly
// serves no page, so a token it refuses sends the person to the extension's
// own options page to pair by hand.

export const INSTANCE_KEY = "instance";

// The person's own machine. A page served from here is a secure context and
// the manifest grants these hosts outright.
const LOOPBACK = new Set(["localhost", "127.0.0.1"]);

/**
 * The instance URL in the one form the extension stores and compares:
 * http or https, no credentials, query or fragment, no trailing slash.
 * Anything else is null.
 */
export function instanceUrl(input) {
  if (typeof input !== "string" || !input.trim()) return null;
  let url;
  try { url = new URL(input.trim()); } catch (_) { return null; }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  if (url.username || url.password || url.search || url.hash) return null;
  return url.origin + url.pathname.replace(/\/+$/, "");
}

// Where an instance can serve the API, relative to its URL, in the order
// pairing tries them: the web app's proxy, then the API itself.
export const WEB_APP_API = "/api/v1/";
export const DIRECT_API = "/v1/";
export const API_ROOTS = [WEB_APP_API, DIRECT_API];

/** The API root a stored value names, or the web app's for anything else. */
const apiPath = (api) => (API_ROOTS.includes(api) ? api : WEB_APP_API);

export const apiRoot = (conn) => `${conn.url}${apiPath(conn.api)}`;
export const extensionRoute = (conn, route) => `${apiRoot(conn)}extension/${route}`;
export const setupPage = (url) => `${url}/extension`;

// The extension's own page, where a person pairs by hand
// (background/connection.js names it PAIRING_PAGE). Outside the extension, as
// in a test, it is the bare name.
const OPTIONS_PAGE = "options.html";
export const optionsPage = () => globalThis.chrome?.runtime?.getURL?.(OPTIONS_PAGE) ?? OPTIONS_PAGE;

/**
 * Where a person pairs again after the instance refused the token: its setup
 * page where the web app serves the API, else the extension's options page.
 */
export const reconnectPage = (conn) => (apiPath(conn.api) === DIRECT_API ? optionsPage() : setupPage(conn.url));

/**
 * Whether a reconnect address is the extension's own page rather than a Job
 * Tracker's. A page on an employer's site cannot link it (Chrome blocks a web
 * page opening an extension page), so the panel says where to go instead.
 */
export const pairsByHand = (reconnect) => typeof reconnect === "string" && !/^https?:/i.test(reconnect);

/** The match pattern host permission for an instance is asked for: its scheme and host, any port. */
export const originPattern = (url) => {
  const { protocol, hostname } = new URL(url);
  return `${protocol}//${hostname}/*`;
};

/**
 * Whether the manifest's content-script patterns already run the setup
 * page bridge on the instance's host: every https host, and the person's
 * own machine. Anywhere else the bridge is registered when pairing.
 */
export const bridgedByManifest = (url) => {
  const { protocol, hostname } = new URL(url);
  return protocol === "https:" || LOOPBACK.has(hostname);
};

/** Plain http to another machine: the token crosses the network unencrypted. */
export const unencrypted = (url) => {
  const { protocol, hostname } = new URL(url);
  return protocol === "http:" && !LOOPBACK.has(hostname);
};

// An opaque token: printable, no whitespace, bounded.
const TOKEN = /^[\x21-\x7e]{16,512}$/;
export const validToken = (token) => typeof token === "string" && TOKEN.test(token);

// RFC 9110 field names. The extension sets the first few itself; the rest are
// the names fetch refuses to send, which it drops without a word, so an
// instance's headers cannot use them. Values are byte strings: fetch throws
// on a character above U+00FF.
const HEADER_NAME = /^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,128}$/;
const RESERVED = new Set([
  "authorization", "content-type", "content-length", "cookie", "host", "origin",
  "accept-charset", "accept-encoding", "access-control-request-headers", "access-control-request-method",
  "connection", "cookie2", "date", "dnt", "expect", "keep-alive", "referer", "set-cookie", "te", "trailer",
  "transfer-encoding", "upgrade", "via",
]);
const RESERVED_PREFIX = /^(proxy-|sec-)/i;
export const MAX_HEADERS = 10;

/**
 * The headers an instance asks for, as a plain name-to-value object, or an
 * error naming the first one that cannot be sent.
 */
export function instanceHeaders(input) {
  const entries = Array.isArray(input) ? input : Object.entries(input || {});
  if (entries.length > MAX_HEADERS) return { error: `At most ${MAX_HEADERS} headers.` };
  const headers = {};
  for (const [rawName, rawValue] of entries) {
    const name = String(rawName ?? "").trim();
    const value = String(rawValue ?? "").trim();
    if (!name && !value) continue;
    if (!HEADER_NAME.test(name)) return { error: `"${name}" is not a header name.` };
    if (RESERVED.has(name.toLowerCase()) || RESERVED_PREFIX.test(name)) return { error: `The extension sets ${name} itself, or the browser will not send it.` };
    if (/[\r\n\0]|[^\x00-\xff]/.test(value) || value.length > 4096) return { error: `The value of ${name} cannot be sent.` };
    if (Object.keys(headers).some((n) => n.toLowerCase() === name.toLowerCase())) return { error: `${name} is listed twice.` };
    headers[name] = value;
  }
  return { headers };
}

/**
 * A connection in its stored shape, or null: {url, token, headers, api}. A
 * token of null is the preset's cookie path. `api` is the root the instance
 * answered at when paired (API_ROOTS); one stored without it is the web
 * app's.
 */
export function connection(raw) {
  if (!raw || typeof raw !== "object") return null;
  const url = instanceUrl(raw.url);
  if (!url) return null;
  const token = raw.token === null || raw.token === undefined ? null : raw.token;
  if (token !== null && !validToken(token)) return null;
  const { headers, error } = instanceHeaders(raw.headers);
  if (error) return null;
  return { url, token, headers, api: apiPath(raw.api) };
}

/** The fetch options every request to an instance carries. */
export function requestInit(conn, init = {}) {
  if (!conn.token) return { ...init, credentials: "include" };
  return {
    ...init,
    credentials: "omit",
    headers: { ...conn.headers, ...(init.headers || {}), authorization: `Bearer ${conn.token}` },
  };
}

/**
 * What a refused request asks the person to do: a paired extension whose
 * token was revoked or expired pairs again (reconnectPage); a preset one on
 * the cookie path signs in to the site.
 */
export const refusal = (conn) => (conn.token ? { reconnect: reconnectPage(conn) } : { signin: conn.url });

export class InstanceStore {
  // storage: chrome.storage.local-shaped; preset: the build's instance URL, or "".
  constructor(storage, preset) {
    this.storage = storage;
    const url = instanceUrl(preset || "");
    this.preset = url ? { url, token: null, headers: {}, api: WEB_APP_API } : null;
  }

  /** The paired connection, else the build's preset, else null. */
  async current() {
    return (await this.paired()) || this.preset;
  }

  /** Only what the person paired; a preset is not a pairing. */
  async paired() {
    return connection((await this.storage.get(INSTANCE_KEY))[INSTANCE_KEY]);
  }

  /** Store a pairing. Returns the connection it replaces, or null. */
  async pair(raw) {
    const next = connection(raw);
    if (!next || !next.token) throw new Error("not a pairing");
    const previous = await this.current();
    await this.storage.set({ [INSTANCE_KEY]: { ...next, pairedAt: Date.now() } });
    return previous;
  }

  /** Forget the pairing. The preset, if the build has one, applies again. */
  async forget() {
    await this.storage.remove(INSTANCE_KEY);
  }
}
