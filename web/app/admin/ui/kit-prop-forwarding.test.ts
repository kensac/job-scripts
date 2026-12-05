import { describe, expect, it } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import ts from 'typescript'

/**
 * A guard for a failure mode the type checker cannot see.
 *
 * TypeScript does not check JSX attribute names that are not valid
 * identifiers, so every `aria-*` and `data-*` attribute is accepted on
 * any component whether or not that component declares it. Verified
 * directly: `<Tag aria-totallyfake="x" />` compiles clean while
 * `<Tag totallyfake="x" />` is an error, on the same component.
 *
 * A kit component that destructures its props and does not spread a rest
 * object therefore SWALLOWS such an attribute. It type-checks, it builds,
 * it renders, and the attribute is simply absent from the DOM. That
 * shipped: a delete button carried `aria-label` in the source, under a
 * comment saying an icon-only control must carry its name, and the
 * rendered button had no accessible name.
 *
 * The check parses rather than pattern-matches. The first version of this
 * test used a regex for the open tag, which stops at the first `>`, and
 * an arrow function in a handler contains one: it passed against the very
 * bug it was written for. A second version scanned by hand and overran on
 * quotes inside expressions. The compiler already knows how to read TSX.
 */

const ROOT = join(__dirname, '..', '..', '..')
const KIT_DIR = join(__dirname, 'kit')
const KIT_FILES = [
  ...readdirSync(KIT_DIR)
    .filter((f) => f.endsWith('.tsx'))
    .map((f) => join(KIT_DIR, f)),
  join(__dirname, 'views.tsx'),
]

interface KitComponent {
  spreadsRest: boolean
  declared: Set<string>
}

/** Which kit components can forward a hyphenated prop, and which cannot. */
function parseKit(): Map<string, KitComponent> {
  const out = new Map<string, KitComponent>()
  for (const file of KIT_FILES) {
    const src = readFileSync(file, 'utf8')
    const sf = ts.createSourceFile(
      file,
      src,
      ts.ScriptTarget.Latest,
      true,
      ts.ScriptKind.TSX,
    )
    for (const stmt of sf.statements) {
      if (!ts.isFunctionDeclaration(stmt) || !stmt.name) continue
      const name = stmt.name.text
      if (!/^[A-Z]/.test(name)) continue
      const param = stmt.parameters[0]
      let spreadsRest = false
      const declared = new Set<string>()
      const bodyText = stmt.body ? stmt.body.getText(sf) : ''
      if (param && ts.isObjectBindingPattern(param.name)) {
        for (const el of param.name.elements) {
          if (el.dotDotDotToken) spreadsRest = true
          const key = el.propertyName
          if (!key || !ts.isStringLiteral(key)) continue
          // Destructuring the prop is not the same as passing it on: a
          // component can pull `'aria-label'` out and then drop it, which
          // looks handled and behaves exactly like never declaring it, so
          // the local it binds to must actually be used in the body.
          const local = el.name.getText(sf)
          if (new RegExp(`\\b${local}\\b`).test(bodyText))
            declared.add(key.text)
        }
      }
      // A component may also just forward the whole props object.
      if (param && ts.isIdentifier(param.name)) spreadsRest = true
      if (/\{\s*\.\.\.(props|rest)\s*\}/.test(bodyText)) spreadsRest = true
      out.set(name, { spreadsRest, declared })
    }
  }
  return out
}

function appFiles(): string[] {
  const acc: string[] = []
  const walk = (dir: string) => {
    for (const entry of readdirSync(dir)) {
      const full = join(dir, entry)
      if (statSync(full).isDirectory()) {
        if (entry === 'api' || entry === 'node_modules') continue
        walk(full)
      } else if (entry.endsWith('.tsx') && !entry.endsWith('.test.tsx')) {
        acc.push(full)
      }
    }
  }
  walk(join(ROOT, 'app', 'admin'))
  walk(join(ROOT, 'app', '(tracker)'))
  return acc
}

describe('hyphenated props reach the DOM', () => {
  it('no call site passes aria-*/data-* to a kit component that would swallow it', () => {
    const kit = parseKit()
    expect(kit.size).toBeGreaterThan(20)
    const offenders: string[] = []

    for (const file of appFiles()) {
      const src = readFileSync(file, 'utf8')
      // Only a file that writes a hyphenated attribute can offend, and
      // parsing is the whole cost of this test: every app file through
      // the compiler took most of the 5 s test budget, so it timed out
      // whenever the machine was busy.
      if (!/\b(aria|data)-[a-z]/.test(src)) continue
      const sf = ts.createSourceFile(
        file,
        src,
        ts.ScriptTarget.Latest,
        true,
        ts.ScriptKind.TSX,
      )
      const visit = (node: ts.Node) => {
        if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
          const tag = node.tagName.getText(sf)
          const comp = kit.get(tag)
          if (comp && !comp.spreadsRest) {
            for (const attr of node.attributes.properties) {
              if (!ts.isJsxAttribute(attr)) continue
              const prop = attr.name.getText(sf)
              if (!/^(aria|data)-/.test(prop)) continue
              if (comp.declared.has(prop)) continue
              const { line } = sf.getLineAndCharacterOfPosition(
                node.getStart(sf),
              )
              offenders.push(
                `${file.slice(ROOT.length + 1)}:${line + 1} <${tag} ${prop}> ` +
                  `(${tag} neither spreads rest props nor declares ${prop})`,
              )
            }
          }
        }
        ts.forEachChild(node, visit)
      }
      visit(sf)
    }
    expect(offenders).toEqual([])
  })
})
