// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { ThemeToggle } from './kit'
import { THEME_INIT_SCRIPT } from './theme-init'

vi.mock('next/navigation', () => ({ usePathname: () => '/lists' }))

/**
 * The theme control the public lists share with the tracker's rail.
 *
 * Its contract is the one the pre-paint script in each layout reads:
 * localStorage 'rampx-theme' holds 'light' or 'dark', absence means
 * follow the system, and <html data-x-theme> always holds the RESOLVED
 * theme. A control that wrote anything else would flash the wrong theme
 * on the next load, which no render of the control itself would show.
 */

let osDark = false
const listeners = new Set<() => void>()

function stubMatchMedia() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    get matches() {
      return query === '(prefers-color-scheme: dark)' && osDark
    },
    media: query,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  }))
}

const html = () => document.documentElement
const button = () => document.querySelector('button')!
const label = () => button().getAttribute('aria-label')
const click = () => act(async () => button().click())
const prePaint = () => new Function(THEME_INIT_SCRIPT)()

describe('ThemeToggle', () => {
  const dom = domTest()
  beforeEach(() => {
    osDark = false
    listeners.clear()
    stubMatchMedia()
    delete html().dataset.xTheme
  })
  afterEach(() => {
    delete html().dataset.xTheme
  })

  it('follows the system when nothing is stored', async () => {
    osDark = true
    await dom.render(<ThemeToggle />)
    expect(label()).toBe('System theme, switch to light')
    expect(html().dataset.xTheme).toBe('dark')
  })

  it('cycles system, light, dark and back, in place', async () => {
    await dom.render(<ThemeToggle />)
    await click()
    expect(label()).toBe('Light theme, switch to dark')
    expect(localStorage.getItem('rampx-theme')).toBe('light')
    expect(html().dataset.xTheme).toBe('light')

    await click()
    expect(label()).toBe('Dark theme, switch to system')
    expect(localStorage.getItem('rampx-theme')).toBe('dark')
    expect(html().dataset.xTheme).toBe('dark')

    await click()
    expect(label()).toBe('System theme, switch to light')
    // System is stored as absence, the value the pre-paint script reads.
    expect(localStorage.getItem('rampx-theme')).toBeNull()
    expect(html().dataset.xTheme).toBe('light')
  })

  it('starts from the stored choice', async () => {
    localStorage.setItem('rampx-theme', 'dark')
    await dom.render(<ThemeToggle />)
    expect(label()).toBe('Dark theme, switch to system')
    expect(html().dataset.xTheme).toBe('dark')
  })

  it('tracks a live OS change only while on system', async () => {
    await dom.render(<ThemeToggle />)
    osDark = true
    act(() => listeners.forEach((fn) => fn()))
    expect(html().dataset.xTheme).toBe('dark')

    await click() // light: the OS no longer decides
    expect(listeners.size).toBe(0)
    expect(html().dataset.xTheme).toBe('light')
  })

  it('leaves what the pre-paint script resolves on the next load', async () => {
    await dom.render(<ThemeToggle />)
    for (const os of [false, true]) {
      osDark = os
      for (let i = 0; i < 3; i++) {
        await click()
        const shown = html().dataset.xTheme
        delete html().dataset.xTheme
        prePaint()
        expect(html().dataset.xTheme).toBe(shown)
      }
    }
  })

  it('is a named, focusable button', async () => {
    await dom.render(<ThemeToggle />)
    expect(button().type).toBe('button')
    button().focus()
    expect(document.activeElement).toBe(button())
  })
})
