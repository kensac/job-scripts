#!/usr/bin/env node
// The job surfaces exist in two copies until the portfolio copy is retired:
// the personal-portfolio repository's app/(jobs) tree, and this web app. A
// change to a job surface lands in both (web/SYNC.md). This script is how
// the two are compared mechanically rather than by eye.
//
// Every file here that came from the portfolio is either MIRRORED or ADAPTED.
// A mirrored file is exactly the portfolio file put through `transform`: the
// route and import moves listed below, nothing else. An adapted file was
// changed by hand for this app's identity, routing or base path; the lock
// file records a digest of the portfolio file it was adapted from, so a
// later change to that portfolio file is reported even though the two
// copies legitimately differ. Files this app owns outright are listed in
// the lock as `own`.
//
//   node scripts/sync.mjs check <portfolio checkout>
//       report every difference: a mirrored file that differs, a portfolio
//       file with no copy here, an adapted file whose source moved on, and a
//       file here that is none of mirrored, adapted or own. Exits 1 on any.
//   node scripts/sync.mjs pull <portfolio checkout> [web paths...]
//       write the transformed portfolio file over each mirrored file named
//       (every mirrored file when none is named). Adapted files are never
//       written: port those by hand, then `adapted`.
//   node scripts/sync.mjs adapted <portfolio checkout> <web path...>
//       record a hand-ported file as adapted from its current portfolio
//       source.
//   node scripts/sync.mjs own <web path...>
//       record a file as this app's own, with no portfolio counterpart.

import { createHash } from 'node:crypto'
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { dirname, join, relative } from 'node:path'

const WEB = join(import.meta.dirname, '..')
const LOCK = join(WEB, 'sync-lock.json')

/** Portfolio prefix to web prefix. Longest match wins, so a narrower
 *  entry overrides a broader one. A null target means the portfolio
 *  subtree is replaced here as a whole (the reason is in `replaced`). */
export const ROUTES = [
  ['app/(jobs)/job-tracker/', 'app/(tracker)/'],
  ['app/(jobs)/job-scripts/', 'app/admin/'],
  ['app/(jobs)/job-lists/', 'app/lists/'],
  ['lib/jobs/', 'lib/jobs/'],
  ['lib/centrifugo/', 'lib/centrifugo/'],
  ['hooks/useCentrifugo.tsx', 'hooks/useCentrifugo.tsx'],
  ['hooks/useClickOutside.tsx', 'hooks/useClickOutside.tsx'],
  ['lib/date.ts', 'lib/date.ts'],
  ['lib/date.test.ts', 'lib/date.test.ts'],
  ['lib/load-phase.ts', 'lib/load-phase.ts'],
  ['lib/load-phase.test.ts', 'lib/load-phase.test.ts'],
  ['lib/saved-views.ts', 'lib/saved-views.ts'],
  ['lib/saved-views.test.ts', 'lib/saved-views.test.ts'],
  ['lib/utils.ts', 'lib/utils.ts'],
  ['tests/dom.tsx', 'tests/dom.tsx'],
  // Replaced: the API is served same-origin by app/api/[...path], which
  // forwards the person's own session instead of a service token.
  ['app/(jobs)/job-tracker/api/', null],
  ['app/(jobs)/job-tracker/api-realtime/', null],
  ['lib/jobs/lists/public-proxy.ts', null],
  ['lib/jobs/lists/public-proxy.test.ts', null],
  ['lib/jobs/lists/discovery-proxy.test.ts', null],
]

/** Where a portfolio path lives here: a path, null when replaced, or
 *  undefined when it is outside the job surfaces altogether. */
export function webPath(portfolioPath) {
  let best = null
  for (const route of ROUTES) {
    const [from] = route
    const hit = from.endsWith('/')
      ? portfolioPath.startsWith(from)
      : portfolioPath === from
    if (hit && (!best || from.length > best[0].length)) best = route
  }
  if (!best) return undefined
  const [from, to] = best
  if (to === null) return null
  return to + portfolioPath.slice(from.length)
}

/** Page prefixes. Next's basePath already applies to links, router calls
 *  and redirects, so these move without the base path. */
const PAGES = [
  ['/job-tracker', '/'],
  ['/job-scripts', '/admin'],
  ['/job-lists', '/lists'],
]

/** Requests the browser makes itself. fetch() and a plain href get no
 *  basePath from Next, so these gain BASE_PATH. Longest first. */
const REQUESTS = [
  ['/job-tracker/api-realtime', '/realtime/user-token'],
  ['/api/centrifugo/token', '/realtime/connection-token'],
  ['/job-tracker/api', '/api/v1'],
  ['/job-scripts/api', '/admin/api'],
  ['/api/job-lists', '/api/v1/public/job-lists'],
]

const ALIASES = [
  ['app/(jobs)/job-tracker/', 'app/(tracker)/'],
  ['app/(jobs)/job-scripts/', 'app/admin/'],
  ['app/(jobs)/job-lists/', 'app/lists/'],
]

const BASE_IMPORT = "import { BASE_PATH } from '@/lib/base-path'"

const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')

/** The portfolio file's text as this app holds it, when mirrored. */
export function transform(text) {
  let out = text
  for (const [from, to] of ALIASES) out = out.split(from).join(to)

  let usesBase = false
  for (const [from, to] of REQUESTS) {
    const f = escapeRe(from)
    // A quoted literal becomes a template literal; inside a JSX attribute
    // it needs braces as well.
    for (const q of ["'", '"']) {
      // A JSX attribute is a name, '=', then the literal; '===' is not.
      const re = new RegExp(
        `((?<=[A-Za-z0-9_-])=)?${q}${f}((?:[/?#][^${q}\\n]*)?)${q}`,
        'g',
      )
      out = out.replace(re, (_, attr, rest) => {
        usesBase = true
        const body = rest.replace(/`/g, '\\`').replace(/\$\{/g, '\\${')
        const lit = '`${BASE_PATH}' + to + body + '`'
        return attr ? `${attr}{${lit}}` : lit
      })
    }
    const tre = new RegExp('`' + f + '(?=[/?#`$])', 'g')
    out = out.replace(tre, () => {
      usesBase = true
      return '`${BASE_PATH}' + to
    })
  }

  // An absolute URL built from the page's own origin, and a cookie's
  // path, are outside what Next prefixes: they gain the base path too. A
  // quoted cookie string becomes a template literal so the base path is
  // interpolated rather than written out as text.
  const surfaces = PAGES.map(([from]) => escapeRe(from)).join('|')
  for (const q of ["'", '"']) {
    const re = new RegExp(
      `${q}([^${q}\\n\`]*path=)(${surfaces})([^${q}\\n\`]*)${q}`,
      'g',
    )
    out = out.replace(re, (_, head, path, tail) => {
      usesBase = true
      return (
        '`' + head.replace(/\$\{/g, '\\${') + '${BASE_PATH}' + path + tail + '`'
      )
    })
  }
  const prefixes = [...REQUESTS, ...PAGES].map(([from]) => from)
  for (const lead of ['${window.location.origin}', 'path=']) {
    for (const from of prefixes) {
      if (out.includes(lead + from)) {
        out = out.split(lead + from).join(lead + '${BASE_PATH}' + from)
        usesBase = true
      }
    }
  }

  // A request path after an interpolation or a host is still a request:
  // it moves like one, and only its prefix changes here.
  for (const [from, to] of REQUESTS) {
    const re = new RegExp(
      `(\\}|https?://[^/'"\`\\s]+)${escapeRe(from)}(?=[/?#'"\`$])`,
      'g',
    )
    out = out.replace(re, (_, lead) => lead + to)
  }

  for (const [from, to] of PAGES) {
    const f = escapeRe(from)
    // '/job-tracker/x' -> '/x'; '/job-tracker' and '/job-tracker?q' -> '/', '/?q'.
    // The path starts a literal, follows an interpolation, or follows an
    // absolute URL's host.
    const re = new RegExp(
      `(['"\`]|\\}|https?://[^/'"\`\\s]+)${f}(/|(?=[?#'"\`$;\\s]))`,
      'g',
    )
    out = out.replace(re, (_, q, slash) =>
      to === '/' ? `${q}/` : `${q}${to}${slash === '/' ? '/' : ''}`,
    )
  }

  if (usesBase && !out.includes(BASE_IMPORT) && inCode(out, '${BASE_PATH}')) {
    out = addImport(out)
  }
  return out
}

/** Whether `needle` occurs outside comments: a rewritten path in a
 *  comment needs no import. Line and block comments are removed roughly
 *  (not inside strings), which is enough for a yes or no. */
function inCode(text, needle) {
  const code = text
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
  return code.includes(needle)
}

/** After the last top-level import (or the directive), so the result still
 *  reads like a hand-written file and the formatter leaves it alone. */
function addImport(text) {
  const lines = text.split('\n')
  let at = -1
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i]
    if (/^import\s/.test(l)) {
      let j = i
      while (!/['"];?\s*$/.test(lines[j]) && j < lines.length - 1) j++
      at = j
      i = j
    } else if (/^['"]use (client|server)['"]/.test(l) && at < 0) {
      at = i
    }
  }
  lines.splice(at + 1, 0, BASE_IMPORT)
  if (at < 0) lines.splice(1, 0, '')
  return lines.join('\n')
}

const sha256 = (text) => createHash('sha256').update(text).digest('hex')

const FORMATTED = /\.(ts|tsx|js|mjs|cjs|jsx|css|json)$/

/** The transform moves paths, which changes line lengths; the formatter
 *  this app lints with decides where the lines then break, so a mirrored
 *  file is what a person running the formatter on it would get. */
async function mirrored(portfolio, src, dst) {
  const text = transform(readFileSync(join(portfolio, src), 'utf8'))
  if (!FORMATTED.test(dst)) return text
  const prettier = await import('prettier')
  const target = join(WEB, dst)
  const options = (await prettier.resolveConfig(target)) ?? {}
  try {
    return await prettier.format(text, { ...options, filepath: target })
  } catch (e) {
    throw new Error(`${src} -> ${dst}: ${String(e.message).split('\n')[0]}`)
  }
}

function walk(root, sub = '') {
  const dir = join(root, sub)
  if (!existsSync(dir)) return []
  if (statSync(dir).isFile()) return [sub]
  const out = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const rel = sub ? `${sub}/${entry.name}` : entry.name
    if (entry.name === 'node_modules' || entry.name.startsWith('.next'))
      continue
    if (entry.isDirectory()) out.push(...walk(root, rel))
    else out.push(rel)
  }
  return out
}

/** Every portfolio file under the mapped roots, with its web path. */
function portfolioFiles(portfolio) {
  const seen = new Map()
  for (const [from] of ROUTES) {
    for (const p of walk(portfolio, from.replace(/\/$/, ''))) {
      const to = webPath(p)
      if (to) seen.set(p, to)
    }
  }
  return seen
}

function readLock() {
  return existsSync(LOCK)
    ? JSON.parse(readFileSync(LOCK, 'utf8'))
    : { adapted: {}, own: [] }
}

function writeLock(lock) {
  const sorted = {
    adapted: Object.fromEntries(
      Object.entries(lock.adapted).sort(([a], [b]) => a.localeCompare(b)),
    ),
    own: [...new Set(lock.own)].sort(),
  }
  writeFileSync(LOCK, JSON.stringify(sorted, null, 2) + '\n')
}

/** Web files that sit under a mapped route, i.e. that could have come from
 *  the portfolio. Anything else in web/ is plainly this app's own. */
function mappedWebFiles() {
  const roots = new Set()
  for (const [, to] of ROUTES) if (to) roots.add(to.replace(/\/$/, ''))
  const out = new Set()
  for (const r of roots) for (const p of walk(WEB, r)) out.add(p)
  return out
}

async function check(portfolio) {
  const lock = readLock()
  const files = portfolioFiles(portfolio)
  const problems = []
  const accounted = new Set([...Object.keys(lock.adapted), ...lock.own])
  for (const [src, dst] of files) {
    accounted.add(dst)
    const text = await mirrored(portfolio, src, dst)
    if (lock.own.includes(dst)) continue
    const adapted = lock.adapted[dst]
    if (adapted) {
      if (adapted.from !== src) continue
      if (adapted.sha256 !== sha256(text)) {
        problems.push(`adapted, source changed: ${dst} (from ${src})`)
      }
      continue
    }
    if (!existsSync(join(WEB, dst))) {
      problems.push(`missing here: ${dst} (from ${src})`)
    } else if (readFileSync(join(WEB, dst), 'utf8') !== text) {
      problems.push(`differs: ${dst} (from ${src})`)
    }
  }
  for (const [dst, { from }] of Object.entries(lock.adapted)) {
    if (!existsSync(join(portfolio, from))) {
      problems.push(`adapted, source gone: ${dst} (from ${from})`)
    }
    if (!existsSync(join(WEB, dst))) problems.push(`adapted, gone here: ${dst}`)
  }
  for (const dst of mappedWebFiles()) {
    if (!accounted.has(dst)) problems.push(`not in the portfolio: ${dst}`)
  }
  for (const p of problems.sort()) console.log(p)
  console.log(
    problems.length
      ? `${problems.length} difference(s) between the two copies`
      : 'the two copies agree',
  )
  return problems.length ? 1 : 0
}

async function pull(portfolio, only) {
  const lock = readLock()
  const files = portfolioFiles(portfolio)
  const wanted = only.length ? new Set(only) : null
  let n = 0
  for (const [src, dst] of files) {
    if (lock.adapted[dst] || lock.own.includes(dst)) continue
    if (wanted && !wanted.has(dst)) continue
    const target = join(WEB, dst)
    mkdirSync(dirname(target), { recursive: true })
    writeFileSync(target, await mirrored(portfolio, src, dst))
    n++
  }
  console.log(`wrote ${n} mirrored file(s)`)
  return 0
}

async function adapted(portfolio, paths) {
  const lock = readLock()
  const sources = new Map(
    [...portfolioFiles(portfolio)].map(([src, dst]) => [dst, src]),
  )
  for (const dst of paths) {
    const src = lock.adapted[dst]?.from ?? sources.get(dst)
    if (!src) {
      console.error(`${dst}: no portfolio file maps here; use \`own\``)
      return 1
    }
    const text = await mirrored(portfolio, src, dst)
    lock.adapted[dst] = { from: src, sha256: sha256(text) }
  }
  writeLock(lock)
  return 0
}

function own(paths) {
  const lock = readLock()
  lock.own.push(...paths)
  writeLock(lock)
  return 0
}

async function main(argv) {
  const [command, ...rest] = argv
  const usage =
    'usage: sync.mjs check|pull|adapted <portfolio> [paths] | own <paths>'
  if (command === 'own')
    return own(rest.map((p) => relative(WEB, join(WEB, p))))
  const [portfolio, ...paths] = rest
  if (!portfolio || !existsSync(join(portfolio, 'app'))) {
    console.error(usage)
    return 2
  }
  if (command === 'check') return check(portfolio)
  if (command === 'pull') return pull(portfolio, paths)
  if (command === 'adapted') return adapted(portfolio, paths)
  console.error(usage)
  return 2
}

if (process.argv[1] === import.meta.filename) {
  process.exit(await main(process.argv.slice(2)))
}
