import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import ts from 'typescript'
import { expect, it } from 'vitest'

/**
 * A list read through `ConnectionFooter` grows as it is scrolled: the next
 * page loads when its end nears the viewport. Anything a page renders after
 * it in the flow (an explanation, a model's freshness, a button) can only
 * be reached once every row has loaded, which for a long list is never.
 * So after a `ConnectionFooter`, a component may render only overlays (a
 * drawer, a modal, a reader, which open over the page) and the tails the
 * kit pins to the bottom of the viewport (`ListTail`, `FooterBar`).
 * Everything else goes above the list, in the header or a toolbar.
 */

const ROOT = join(process.cwd(), 'app')
const ALLOWED_AFTER =
  /^(ListTail|FooterBar|Drawer|Modal)$|(Drawer|Modal|Reader)$/

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

function tagName(node: ts.Node): string | null {
  if (ts.isJsxElement(node)) return node.openingElement.tagName.getText()
  if (ts.isJsxSelfClosingElement(node)) return node.tagName.getText()
  return null
}

/** The JSX elements an expression can render: `a && <X/>`, `a ? <X/> : <Y/>`. */
function rendered(node: ts.Node): ts.Node[] {
  if (ts.isJsxElement(node) || ts.isJsxSelfClosingElement(node)) return [node]
  if (ts.isJsxFragment(node)) return [node]
  if (ts.isParenthesizedExpression(node)) return rendered(node.expression)
  if (ts.isBinaryExpression(node)) return rendered(node.right)
  if (ts.isConditionalExpression(node))
    return [...rendered(node.whenTrue), ...rendered(node.whenFalse)]
  return []
}

function containsFooter(node: ts.Node): boolean {
  if (tagName(node) === 'ConnectionFooter') return true
  let found = false
  node.forEachChild((child) => {
    if (!found && containsFooter(child)) found = true
  })
  return found
}

/** Whether a JSX child rendered after a growing list is allowed there. */
function allowedAfter(child: ts.JsxChild): boolean {
  if (ts.isJsxText(child)) return child.containsOnlyTriviaWhiteSpaces
  if (ts.isJsxExpression(child)) {
    if (!child.expression) return true
    const nodes = rendered(child.expression)
    return nodes.every((n) => {
      const name = tagName(n)
      return name !== null && ALLOWED_AFTER.test(name)
    })
  }
  const name = tagName(child)
  return name !== null && ALLOWED_AFTER.test(name)
}

/** Each place in `file` that renders something after a growing list. */
function violations(file: string): string[] {
  const text = readFileSync(file, 'utf8')
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true)
  const found: string[] = []
  const visit = (node: ts.Node) => {
    if (ts.isJsxElement(node) || ts.isJsxFragment(node)) {
      const children = node.children
      const at = children.findIndex((c) => containsFooter(c))
      if (at >= 0) {
        for (const later of children.slice(at + 1)) {
          if (!allowedAfter(later)) {
            const { line } = sf.getLineAndCharacterOfPosition(later.getStart())
            found.push(`${relative(process.cwd(), file)}:${line + 1}`)
          }
        }
      }
    }
    node.forEachChild(visit)
  }
  visit(sf)
  return found
}

it('renders nothing after a list that grows as it is scrolled', () => {
  const files = sources(ROOT)
  expect(files.length).toBeGreaterThan(50)
  expect(files.flatMap(violations)).toEqual([])
})

it('catches content after a growing list', () => {
  const file = join(process.cwd(), 'list-tail.fixture.tsx')
  const sf = `
    export function Page() {
      return (
        <div>
          <Panel>
            <ConnectionFooter list={list} noun="rows" empty="none" />
          </Panel>
          <p>Ranked by a model fitted yesterday.</p>
          <JobDrawer jobId={id} />
        </div>
      )
    }`
  const parsed = ts.createSourceFile(file, sf, ts.ScriptTarget.Latest, true)
  const children: ts.JsxChild[] = []
  const visit = (node: ts.Node) => {
    if (ts.isJsxElement(node) && tagName(node) === 'div') {
      const at = node.children.findIndex((c) => containsFooter(c))
      children.push(...node.children.slice(at + 1))
    }
    node.forEachChild(visit)
  }
  visit(parsed)
  const bad = children.filter((c) => !allowedAfter(c))
  expect(bad.map((c) => tagName(c))).toEqual(['p'])
})
