import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, vi } from 'vitest'

export function domTest() {
  let container: HTMLDivElement
  let root: ReturnType<typeof createRoot>
  beforeEach(() => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        observe() {}
        disconnect() {}
      },
    )
    container = document.createElement('div')
    document.body.append(container)
    root = createRoot(container)
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    container.remove()
    // State a component saved for the viewer must not leak into the next test.
    try {
      window.localStorage.clear()
    } catch {}
    vi.unstubAllGlobals()
    vi.clearAllMocks()
  })
  return {
    render: async (node: ReactNode) => {
      await act(async () => root.render(node))
    },
    click: async (label: string) => {
      const button = Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent?.trim() === label,
      )
      if (!button) throw new Error(`Missing button: ${label}`)
      await act(async () => button.click())
    },
    text: () => document.body.textContent ?? '',
  }
}

export function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((yes, no) => {
    resolve = yes
    reject = no
  })
  return { promise, resolve, reject }
}
