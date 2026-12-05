#!/usr/bin/env node
/**
 * Keeps the message catalog current (docs/agents/frontend.md, strings).
 *
 *   node scripts/messages.mjs check   exit 1 if the catalog is out of order
 *                                     or holds a key no code uses
 *   node scripts/messages.mjs fix     rewrite it in key order
 *
 * A key the code uses but the catalog lacks is the typecheck's to catch:
 * global.d.ts types every key from messages/en.json.
 */
import { readdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'

const ROOT = path.resolve(import.meta.dirname, '..')
const CATALOG = path.join(ROOT, 'messages', 'en.json')
const SKIP = new Set(['node_modules', '.next', 'coverage', 'out', 'scripts'])

/** The catalog's keys, dotted. */
export function keysOf(catalog, prefix = '') {
  return Object.entries(catalog).flatMap(([k, v]) =>
    v && typeof v === 'object'
      ? keysOf(v, `${prefix}${k}.`)
      : [`${prefix}${k}`],
  )
}

/** The catalog with every level's keys in order, as it is written. */
export function canonical(catalog) {
  const sort = (v) =>
    v && typeof v === 'object'
      ? Object.fromEntries(
          Object.keys(v)
            .sort()
            .map((k) => [k, sort(v[k])]),
        )
      : v
  return JSON.stringify(sort(catalog), null, 2) + '\n'
}

/**
 * The keys one source file can reach: each namespace it opens
 * (useTranslations / getTranslations, with or without one) joined to each
 * key-shaped string literal in it. Generous on purpose: a key is reported
 * unused only when no file could be using it.
 */
export function keysUsedIn(source) {
  const spaces = new Set()
  const opens =
    /\b(?:useTranslations|getTranslations)\(\s*(?:['"`]([\w.]+)['"`]|\{[^}]*namespace:\s*['"`]([\w.]+)['"`][^}]*\})?\s*\)/g
  for (const m of source.matchAll(opens)) spaces.add(m[1] ?? m[2] ?? '')
  if (spaces.size === 0) return new Set()
  const used = new Set()
  for (const m of source.matchAll(/['"`]([A-Za-z_][\w.]*)['"`]/g)) {
    for (const ns of spaces) used.add(ns ? `${ns}.${m[1]}` : m[1])
  }
  return used
}

function sources(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    if (SKIP.has(e.name)) return []
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return sources(p)
    return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : []
  })
}

export function unusedKeys(catalog, files) {
  const used = new Set()
  for (const f of files) {
    for (const k of keysUsedIn(readFileSync(f, 'utf8'))) used.add(k)
  }
  return keysOf(catalog).filter((k) => !used.has(k))
}

function main(cmd) {
  const text = readFileSync(CATALOG, 'utf8')
  const catalog = JSON.parse(text)
  if (cmd === 'fix') {
    writeFileSync(CATALOG, canonical(catalog))
    return 0
  }
  if (cmd !== 'check') {
    console.error('usage: messages.mjs check|fix')
    return 2
  }
  let failed = 0
  if (text !== canonical(catalog)) {
    console.error(
      'messages/en.json is not in key order: run npm run messages -- fix',
    )
    failed = 1
  }
  for (const k of unusedKeys(catalog, sources(ROOT))) {
    console.error(`unused message: ${k}`)
    failed = 1
  }
  if (!failed) console.log('the catalog is current')
  return failed
}

if (import.meta.url === `file://${process.argv[1]}`) {
  process.exit(main(process.argv[2]))
}
