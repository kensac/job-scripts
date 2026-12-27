// The server's say over the bundled features, read from the instance's
// public route and validated to the byte before anything trusts it. Data only:
// four switches and a per-adapter kill switch. No selector, script, event
// or navigation ever arrives through the policy; those stay in the reviewed
// package. The table store below is the one deliberate exception, chosen
// for developer-mode and self-hosted installs (the maintainer, 2026-09-09): the
// form table a reader runs from (adapters/tables, format in
// adapters/table-format.js), published by the API and pinned per fill, with
// the bundled table as the fallback.
//
// One in-flight refresh per adapter, a cache in chrome.storage.local pinned
// to the fetch time, reuse only while the server's max_age holds, and a
// failure never turns a cached answer into defaults: with nothing valid to
// hand the caller gets unavailable and decides (the policy pauses, the
// table falls back to the bundled one).
import { tableProblems } from "../adapters/table-format.js";

const POLICY_SCHEMA = 1;
const POLICY_FEATURES = ["autofill", "ai_suggestions", "resume_upload", "auto_advance"];
const POLICY_REASONS = new Set([null, "FEATURE_DISABLED", "ADAPTER_DISABLED"]);
const ADAPTER_ID = /^[a-z0-9][a-z0-9_.-]{0,63}$/;
const HEX64 = /^[0-9a-f]{64}$/;
// The longest reuse the server can ask for: the upper bound of
// ExtensionPolicy.max_age_seconds (src/api/config_keys/extension.py), which
// a table manifest carries as well.
const MAX_AGE_LIMIT_SECONDS = 86400;

const sortedKeys = (o) => Object.keys(o).sort().join(",");

// A strict copy of a policy response, or null. Every key is checked, nothing
// unknown is carried, so a corrupt cache and a surprising server answer
// both read as "no configuration" rather than as permission.
function validatePolicy(raw, adapter) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  if (sortedKeys(raw) !== "adapter,features,max_age_seconds,revision,schema_version") return null;
  if (raw.schema_version !== POLICY_SCHEMA) return null;
  if (typeof raw.revision !== "string" || !HEX64.test(raw.revision)) return null;
  if (typeof raw.adapter !== "string" || !ADAPTER_ID.test(raw.adapter)) return null;
  if (adapter && raw.adapter !== adapter) return null;
  if (!Number.isInteger(raw.max_age_seconds) || raw.max_age_seconds < 0 || raw.max_age_seconds > MAX_AGE_LIMIT_SECONDS) return null;
  const f = raw.features;
  if (!f || typeof f !== "object" || Array.isArray(f)) return null;
  if (sortedKeys(f) !== [...POLICY_FEATURES].sort().join(",")) return null;
  const features = {};
  for (const name of POLICY_FEATURES) {
    const v = f[name];
    if (!v || typeof v !== "object" || Array.isArray(v)) return null;
    if (sortedKeys(v) !== "allowed,reason") return null;
    if (typeof v.allowed !== "boolean" || !POLICY_REASONS.has(v.reason)) return null;
    if (v.allowed && v.reason !== null) return null;
    if (!v.allowed && v.reason === null) return null;
    features[name] = { allowed: v.allowed, reason: v.reason };
  }
  return {
    schema_version: POLICY_SCHEMA,
    revision: raw.revision,
    adapter: raw.adapter,
    max_age_seconds: raw.max_age_seconds,
    features,
  };
}

const TABLE_SCHEMA = 1;

async function chunkChainDigest(parts) {
  let previous = new Uint8Array(32);
  const domain = new TextEncoder().encode("form-table-chunk-v1\0");
  for (let index = 0; index < parts.length; index++) {
    const chunkDigest = new Uint8Array(await crypto.subtle.digest("SHA-256", parts[index]));
    const header = new Uint8Array(domain.length + 32 + 8 + 8 + 32);
    header.set(domain);
    header.set(previous, domain.length);
    const view = new DataView(header.buffer);
    view.setBigUint64(domain.length + 32, BigInt(index));
    view.setBigUint64(domain.length + 40, BigInt(parts[index].length));
    header.set(chunkDigest, domain.length + 48);
    previous = new Uint8Array(await crypto.subtle.digest("SHA-256", header));
  }
  return Array.from(previous, (b) => b.toString(16).padStart(2, "0")).join("");
}

const MANIFEST_KEYS = "chunk_count,digest_algorithm,max_age_seconds,revision,schema_version,system";
const CACHED_KEYS = "chunk_count,chunks,digest_algorithm,max_age_seconds,revision,schema_version,system";
const CHUNK_KEYS = "index,payload,revision,schema_version,system";

// The manifest's identity, with or without the chunks a cached copy carries.
function validManifest(raw, system) {
  return !!raw && typeof raw === "object" && !Array.isArray(raw) &&
    raw.schema_version === TABLE_SCHEMA && raw.digest_algorithm === "chunk-chain-sha256" &&
    Number.isSafeInteger(raw.chunk_count) && raw.chunk_count >= 1 &&
    typeof raw.revision === "string" && HEX64.test(raw.revision) &&
    raw.system === system && ADAPTER_ID.test(system) &&
    Number.isInteger(raw.max_age_seconds) && raw.max_age_seconds >= 0 && raw.max_age_seconds <= MAX_AGE_LIMIT_SECONDS;
}

// A published table is trusted only by DECODING it: the chunks chain to the
// revision the server named, and the table inside is one this build's reader
// can run (tableProblems, the check the build runs on the bundled tables)
// for this system. Anything else is no table, and the bundled one applies;
// so is a table in a format newer than this build.
async function validateTable(raw) {
  if (sortedKeys(raw) !== CACHED_KEYS) return null;
  if (!Array.isArray(raw.chunks) || raw.chunks.length !== raw.chunk_count) return null;
  let parts;
  try {
    parts = raw.chunks.map((value) => Uint8Array.from(atob(value), (c) => c.charCodeAt(0)));
  } catch (_) { return null; }
  if ((await chunkChainDigest(parts)) !== raw.revision) return null;
  const bytes = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let offset = 0;
  for (const part of parts) { bytes.set(part, offset); offset += part.length; }
  let table;
  try { table = JSON.parse(new TextDecoder().decode(bytes)); } catch (_) { return null; }
  if (tableProblems(table).length || table.system !== raw.system) return null;
  return { schema_version: TABLE_SCHEMA, revision: raw.revision, system: raw.system,
    max_age_seconds: raw.max_age_seconds, table };
}

export class PolicyStore {
  // storage: chrome.storage.local-shaped (get/set/remove with promises);
  // fetchFn: fetch; route: resolves to {url, init} for the connected
  // instance's route, or null when there is none. The routes are public on
  // the API, which answers them alike for everyone; they are fetched the way
  // every request to the instance is (instance.js, requestInit), because an
  // instance may sit behind an authenticating proxy, and a redirect to a
  // sign-in is an unavailable answer, not a page to parse. now: a clock.
  constructor(storage, fetchFn, base, now = () => Date.now()) {
    this.storage = storage;
    // Called free, never as this.fetch(...): fetch is a method of the global
    // scope, so any other receiver throws "Illegal invocation", which the
    // catch in refresh reported as NETWORK on every page (2026-09-10).
    this.fetch = (url, options) => fetchFn(url, options);
    this.base = base;
    this.now = now;
    this.inflight = new Map();
  }

  get prefix() {
    return "policy";
  }

  get schema() { return POLICY_SCHEMA; }

  // The route's query for one adapter.
  query(adapter) {
    return `schema_version=${this.schema}&adapter=${encodeURIComponent(adapter)}`;
  }

  // Sync or async; a subclass decodes.
  validate(raw, adapter) {
    return validatePolicy(raw, adapter);
  }

  key(adapter) {
    return `${this.prefix}:${this.schema}:${adapter}`;
  }

  // {ok: true, config, cached} or {ok: false, unavailable: true, reason}.
  resolve(adapter) {
    if (typeof adapter !== "string" || !ADAPTER_ID.test(adapter)) {
      return Promise.resolve({ ok: false, unavailable: true, reason: "BAD_ADAPTER" });
    }
    const key = this.key(adapter);
    let work = this.inflight.get(key);
    if (!work) {
      work = this.refresh(adapter, key).finally(() => {
        if (this.inflight.get(key) === work) this.inflight.delete(key);
      });
      this.inflight.set(key, work);
    }
    return work;
  }

  async refresh(adapter, key) {
    const route = await this.base();
    if (!route) return { ok: false, unavailable: true, reason: "UNCONNECTED" };
    const base = route.url;
    const init = { ...route.init, cache: "no-store", redirect: "manual" };
    const cached = await this.cached(key, adapter, base);
    let fresh = null;
    let raw = null;
    let reason = "UNAVAILABLE";
    try {
      const url = `${base}?${this.query(adapter)}`;
      const res = await this.fetch(url, init);
      if (res.status === 200) {
        raw = await res.json();
        fresh = await this.validate(raw, adapter, base, init);
        if (!fresh) reason = "INVALID_RESPONSE";
      } else if (res.status === 404) reason = "NOT_PUBLISHED";
      else if (res.status === 409) reason = "UNSUPPORTED_SCHEMA";
      else if (res.status === 503) reason = "INVALID_POLICY";
      else reason = `HTTP_${res.status}`;
    } catch (_) {
      reason = "NETWORK";
    }
    if (fresh) {
      // max_age 0 permits this fill only: nothing is kept for offline reuse.
      // The response is cached as received and validated again on read.
      if (fresh.max_age_seconds > 0) await this.storage.set({ [key]: { fetchedAt: this.now(), base, config: raw } });
      else await this.storage.remove(key);
      return { ok: true, config: fresh, cached: false };
    }
    if (cached) return { ok: true, config: cached, cached: true, reason };
    return { ok: false, unavailable: true, reason };
  }

  // The stored response while it is still inside the server's max_age. A
  // stamp in the future, a moved clock or a corrupt entry cannot extend it,
  // and an answer from another instance is not this one's.
  async cached(key, adapter, base) {
    const got = await this.storage.get(key);
    const entry = got && got[key];
    if (!entry || typeof entry !== "object" || typeof entry.fetchedAt !== "number") return null;
    if (entry.base !== base) return null;
    const config = await this.validate(entry.config, adapter, base);
    if (!config || config.max_age_seconds <= 0) return null;
    const now = this.now();
    if (entry.fetchedAt > now) return null;
    if (now - entry.fetchedAt > config.max_age_seconds * 1000) return null;
    return config;
  }
}

export class TableStore extends PolicyStore {
  get prefix() {
    return "table";
  }

  get schema() { return TABLE_SCHEMA; }

  query(system) {
    return `schema_version=${this.schema}&system=${encodeURIComponent(system)}`;
  }

  async validate(raw, system, base, init) {
    if (!validManifest(raw, system)) return null;
    if (sortedKeys(raw) === MANIFEST_KEYS) {
      const chunks = [];
      for (let index = 0; index < raw.chunk_count; index++) {
        const url = `${base}?${this.query(system)}&revision=${encodeURIComponent(raw.revision)}&chunk_index=${index}`;
        const response = await this.fetch(url, init);
        if (response.status !== 200) return null;
        const part = await response.json();
        if (!part || sortedKeys(part) !== CHUNK_KEYS ||
            part.system !== system || part.revision !== raw.revision || part.index !== index ||
            part.schema_version !== TABLE_SCHEMA || typeof part.payload !== "string") return null;
        chunks.push(part.payload);
      }
      raw.chunks = chunks;
    }
    return validateTable(raw);
  }
}
