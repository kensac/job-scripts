const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const nodeCrypto = require('node:crypto');

// The worker's globals the decoder needs: base64 and digest.
const context = { URL, atob, TextDecoder, TextEncoder, crypto: globalThis.crypto };
// policy.js imports the table format's check; the two run as one script.
const source = (file) => fs.readFileSync(path.join(__dirname, '../../extension', file), 'utf8')
  .replace(/^import .*$/gm, '').replace(/^export /gm, '');
const { PolicyStore: Store, TableStore } = vm.runInNewContext(
  source('adapters/table-format.js') + source('background/policy.js') + '; ({ PolicyStore, TableStore })',
  context,
);
const BASE_URL = 'https://tracker.example/app/api/extension/config';
const TABLES_URL = 'https://tracker.example/app/api/extension/table';
// The store resolves its route from the connected instance on every refresh,
// with the options every request to that instance carries.
const INIT = { credentials: 'omit', headers: { 'cf-access-client-id': 'id', authorization: 'Bearer token' } };
const BASE = async () => ({ url: BASE_URL, init: INIT });
const TABLES = async () => ({ url: TABLES_URL, init: INIT });

function storage() {
  const data = {};
  return {
    data,
    get: async key => ({ [key]: data[key] === undefined ? undefined : structuredClone(data[key]) }),
    set: async values => Object.assign(data, structuredClone(values)),
    remove: async key => { delete data[key]; },
  };
}
const revision = 'a'.repeat(64);
function config(overrides = {}) {
  const on = { allowed: true, reason: null };
  return {
    schema_version: 1,
    revision,
    adapter: 'greenhouse',
    max_age_seconds: 300,
    features: { autofill: on, ai_suggestions: on, resume_upload: on, auto_advance: on },
    ...overrides,
  };
}
function responder(status, body) {
  const calls = [];
  const fetchFn = async (url, init) => {
    calls.push({ url, init });
    return { status, json: async () => (typeof body === 'function' ? body() : body) };
  };
  return { fetchFn, calls };
}

test('a fresh response is validated, cached and served from the instance route', async () => {
  const saved = storage();
  const { fetchFn, calls } = responder(200, config());
  const got = await new Store(saved, fetchFn, BASE, () => 1000).resolve('greenhouse');
  assert.equal(got.ok, true);
  assert.equal(got.cached, false);
  assert.equal(got.config.features.autofill.allowed, true);
  assert.equal(calls[0].init.redirect, 'manual');
  assert.deepEqual(calls[0].init.headers, INIT.headers);
  assert.equal(calls[0].init.credentials, 'omit');
  assert.equal(calls[0].url, `${BASE_URL}?schema_version=1&adapter=greenhouse`);
  assert.equal(saved.data['policy:1:greenhouse'].fetchedAt, 1000);
});

test('a cached disablement survives an outage and never turns back into enabled defaults', async () => {
  const saved = storage();
  const off = { allowed: false, reason: 'ADAPTER_DISABLED' };
  const disabled = config({ features: { autofill: off, ai_suggestions: off, resume_upload: off, auto_advance: off } });
  await new Store(saved, responder(200, disabled).fetchFn, BASE, () => 1000).resolve('greenhouse');
  const later = await new Store(saved, async () => { throw new Error('offline'); }, BASE, () => 1000 + 60_000).resolve('greenhouse');
  assert.equal(later.ok, true);
  assert.equal(later.cached, true);
  assert.equal(later.reason, 'NETWORK');
  assert.equal(later.config.features.autofill.allowed, false);
  assert.equal(later.config.features.autofill.reason, 'ADAPTER_DISABLED');
});

test('no valid response and no unexpired cache is unavailable, not permission', async () => {
  for (const [status, reason] of [[409, 'UNSUPPORTED_SCHEMA'], [503, 'INVALID_POLICY'], [500, 'HTTP_500']]) {
    const got = await new Store(storage(), responder(status, {}).fetchFn, BASE).resolve('greenhouse');
    assert.equal(got.ok, false); assert.equal(got.unavailable, true); assert.equal(got.reason, reason);
  }
  const invalid = await new Store(storage(), responder(200, { ...config(), extra: 1 }).fetchFn, BASE).resolve('greenhouse');
  assert.equal(invalid.ok, false); assert.equal(invalid.reason, 'INVALID_RESPONSE');
  const wrongAdapter = await new Store(storage(), responder(200, config({ adapter: 'lever' })).fetchFn, BASE).resolve('greenhouse');
  assert.equal(wrongAdapter.ok, false);
  const contradictory = config();
  contradictory.features.autofill = { allowed: false, reason: null };
  assert.equal((await new Store(storage(), responder(200, contradictory).fetchFn, BASE).resolve('greenhouse')).ok, false);
});

test('the cache expires on the server clock, and a future or corrupt stamp does not extend it', async () => {
  const saved = storage();
  await new Store(saved, responder(200, config({ max_age_seconds: 60 })).fetchFn, BASE, () => 1000).resolve('greenhouse');
  const offline = async () => { throw new Error('offline'); };
  assert.equal((await new Store(saved, offline, BASE, () => 1000 + 59_000).resolve('greenhouse')).ok, true);
  assert.equal((await new Store(saved, offline, BASE, () => 1000 + 61_000).resolve('greenhouse')).ok, false);
  saved.data['policy:1:greenhouse'].fetchedAt = 5_000_000;
  assert.equal((await new Store(saved, offline, BASE, () => 1000 + 30_000).resolve('greenhouse')).ok, false);
  saved.data['policy:1:greenhouse'] = { fetchedAt: 1000, config: { ...config(), features: null } };
  assert.equal((await new Store(saved, offline, BASE, () => 1000 + 30_000).resolve('greenhouse')).ok, false);
});

test('max_age 0 permits the fresh operation only, with nothing kept for reuse', async () => {
  const saved = storage();
  const got = await new Store(saved, responder(200, config({ max_age_seconds: 0 })).fetchFn, BASE, () => 1000).resolve('greenhouse');
  assert.equal(got.ok, true);
  assert.equal(saved.data['policy:1:greenhouse'], undefined);
  assert.equal((await new Store(saved, async () => { throw new Error('offline'); }, BASE, () => 1001).resolve('greenhouse')).ok, false);
});

// A published table the way the API serves it: a manifest naming the chunk
// chain digest, then each chunk by revision and index.
function chainDigest(pieces) {
  let digest = Buffer.alloc(32);
  for (const [index, piece] of pieces.entries()) {
    const indexBytes = Buffer.alloc(8);
    indexBytes.writeBigUInt64BE(BigInt(index));
    const lengthBytes = Buffer.alloc(8);
    lengthBytes.writeBigUInt64BE(BigInt(piece.length));
    digest = nodeCrypto.createHash('sha256').update(Buffer.concat([
      Buffer.from('form-table-chunk-v1\0'), digest, indexBytes, lengthBytes,
      nodeCrypto.createHash('sha256').update(piece).digest(),
    ])).digest();
  }
  return digest.toString('hex');
}
function published(pieces, overrides = {}) {
  const seen = [];
  const manifest = {
    schema_version: 1, system: 'workable', revision: chainDigest(pieces), max_age_seconds: 300,
    digest_algorithm: 'chunk-chain-sha256', chunk_count: pieces.length,
    ...overrides,
  };
  const fetchFn = async (url, init) => {
    seen.push(url);
    // Every chunk goes to the instance the way the manifest did.
    assert.deepEqual(init.headers, INIT.headers);
    const index = new URL(url).searchParams.get('chunk_index');
    if (index === null) return { status: 200, json: async () => manifest };
    assert.equal(new URL(url).searchParams.get('system'), 'workable');
    return { status: 200, json: async () => ({ schema_version: 1, system: 'workable',
      revision: manifest.revision, index: Number(index), payload: pieces[Number(index)].toString('base64') }) };
  };
  return { fetchFn, seen };
}
const table = { system: 'workable', label: 'Workable', pages: ['https://apply.workable.com/*'], facts: [{ fact: 'email', control: 'input[name="email"]' }] };
const tableBytes = (t = table) => Buffer.from(JSON.stringify(t));

test('a chunked table verifies every byte before it is cached', async () => {
  const raw = tableBytes();
  const { fetchFn, seen } = published([raw.subarray(0, 17), raw.subarray(17)]);
  const saved = storage();
  const got = await new TableStore(saved, fetchFn, TABLES, () => 1000).resolve('workable');
  assert.equal(got.ok, true);
  assert.deepEqual(JSON.parse(JSON.stringify(got.config.table)), table);
  assert.equal(seen.length, 3);
  assert.equal(saved.data['table:1:workable'].config.chunks.length, 2);
  const cached = await new TableStore(saved, async () => { throw new Error('offline'); }, TABLES, () => 2000).resolve('workable');
  assert.equal(cached.cached, true);
  assert.equal(cached.config.table.system, 'workable');
  saved.data['table:1:workable'].config.chunks[1] = Buffer.from('broken').toString('base64');
  const corrupt = await new TableStore(saved, async () => { throw new Error('offline'); }, TABLES, () => 3000).resolve('workable');
  assert.equal(corrupt.ok, false);
});

test('an invalid chunk manifest causes no chunk requests', async () => {
  for (const overrides of [{ chunk_count: 1.5 }, { digest_algorithm: 'raw-sha256' }, { extra: 1 }]) {
    const { fetchFn, seen } = published([tableBytes()], overrides);
    const result = await new TableStore(storage(), fetchFn, TABLES).resolve('workable');
    assert.equal(result.ok, false);
    assert.equal(seen.length, 1);
  }
});

test('a table that does not match its digest, is not this system, or fails the format is no table', async () => {
  const cases = [
    published([tableBytes()], { revision: 'b'.repeat(64) }),
    published([tableBytes({ ...table, system: 'lever' })]),
    published([tableBytes({ ...table, pages: [] })]),
    // A key from a format newer than this build: its reader cannot run it.
    published([tableBytes({ ...table, later: true })]),
    published([Buffer.from('not json')]),
  ];
  for (const { fetchFn } of cases) {
    const got = await new TableStore(storage(), fetchFn, TABLES).resolve('workable');
    assert.equal(got.ok, false);
    assert.equal(got.reason, 'INVALID_RESPONSE');
  }
  const none = await new TableStore(storage(), responder(404, {}).fetchFn, TABLES).resolve('workable');
  assert.equal(none.ok, false);
  assert.equal(none.reason, 'NOT_PUBLISHED');
});

test('concurrent refreshes for one adapter share a single request', async () => {
  const { fetchFn, calls } = responder(200, config());
  const store = new Store(storage(), fetchFn, BASE);
  const [a, b] = await Promise.all([store.resolve('greenhouse'), store.resolve('greenhouse')]);
  assert.equal(calls.length, 1);
  assert.equal(a.config.revision, b.config.revision);
  assert.equal((await store.resolve('not an adapter')).reason, 'BAD_ADAPTER');
});

// The worker passes the global fetch in. A method call on the store is a
// different receiver, which real fetch answers with "Illegal invocation" and
// refresh's catch turned into NETWORK on every page (2026-09-10).
test('fetch is called free of the store, the way the global scope demands', async () => {
  const strict = function (url, init) {
    if (this !== undefined && this !== globalThis) {
      throw new TypeError("Failed to execute 'fetch' on 'Window': Illegal invocation");
    }
    return responder(200, config({ adapter: 'greenhouse' })).fetchFn(url, init);
  };
  const got = await new Store(storage(), strict, BASE).resolve('greenhouse');
  assert.equal(got.ok, true);
  assert.equal(got.reason, undefined);
});

test('with no instance connected nothing is fetched and the policy is unavailable', async () => {
  const { fetchFn, calls } = responder(200, config());
  const got = await new Store(storage(), fetchFn, async () => null).resolve('greenhouse');
  assert.equal(got.ok, false);
  assert.equal(got.unavailable, true);
  assert.equal(got.reason, 'UNCONNECTED');
  assert.equal(calls.length, 0);
});

test("a cached answer from another instance is not this instance's", async () => {
  const saved = storage();
  await new Store(saved, responder(200, config()).fetchFn, BASE, () => 1000).resolve('greenhouse');
  const offline = async () => { throw new Error('offline'); };
  const other = async () => ({ url: 'https://other-tracker.example/api/extension/config', init: INIT });
  const got = await new Store(saved, offline, other, () => 2000).resolve('greenhouse');
  assert.equal(got.ok, false);
  assert.equal((await new Store(saved, offline, BASE, () => 2000).resolve('greenhouse')).ok, true);
});
