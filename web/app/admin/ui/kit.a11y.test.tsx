// @vitest-environment jsdom
import { act, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import {
  Btn,
  ConfirmBtn,
  Drawer,
  Menu,
  Meter,
  Modal,
  MultiMenu,
  Popover,
  SwitchX,
  Tag,
} from './kit'

vi.mock('next/navigation', () => ({ usePathname: () => '/admin' }))

/**
 * A regression guard for one specific, silent failure mode.
 *
 * TypeScript does not check hyphenated JSX attributes against a
 * component's prop type, so `<ConfirmBtn aria-label="..." />` compiled
 * cleanly against a ConfirmBtn that neither declared nor forwarded it,
 * and the label was dropped at render. The source read as labelled, the
 * rendered button had no accessible name, and nothing anywhere failed.
 *
 * Every kit component that a call site names this way is asserted here,
 * because a type error cannot do it for us.
 */
describe('kit components forward an accessible name', () => {
  const dom = domTest()
  const nameOf = (sel: string) =>
    document.querySelector(sel)?.getAttribute('aria-label')

  it('Btn', async () => {
    await dom.render(<Btn aria-label="Pull all sources">x</Btn>)
    expect(nameOf('button')).toBe('Pull all sources')
  })

  it('ConfirmBtn', async () => {
    await dom.render(
      <ConfirmBtn
        aria-label="Delete filter Quant"
        confirm="Sure?"
        onConfirm={() => {}}
      >
        x
      </ConfirmBtn>,
    )
    expect(nameOf('button')).toBe('Delete filter Quant')
  })

  it('Tag with an action', async () => {
    await dom.render(
      <Tag aria-label="Filter by rejected" onClick={() => {}}>
        rejected
      </Tag>,
    )
    expect(nameOf('button')).toBe('Filter by rejected')
  })

  it('SwitchX', async () => {
    await dom.render(
      <SwitchX aria-label="Source active" checked onChange={() => {}} />,
    )
    expect(nameOf('[role="switch"]')).toBe('Source active')
  })

  it('Meter names itself from a string label', async () => {
    await dom.render(<Meter value={4} max={10} label="Tokens this week" />)
    expect(nameOf('[role="meter"]')).toBe('Tokens this week')
  })

  it('Meter takes an explicit name when its label is not a string', async () => {
    await dom.render(
      <Meter
        value={4}
        max={10}
        label={<b>Tokens</b>}
        aria-label="Tokens this week"
      />,
    )
    expect(nameOf('[role="meter"]')).toBe('Tokens this week')
  })
})

describe('kit overlays escape overflow ancestors', () => {
  const dom = domTest()

  it('portals a Menu and returns focus after Escape', async () => {
    HTMLElement.prototype.scrollIntoView = vi.fn()
    const pick = vi.fn()
    await dom.render(
      <div className="overflow-hidden">
        <Menu
          label="Status"
          value={null}
          options={[
            { value: 'open', label: 'Open' },
            { value: 'closed', label: 'Closed' },
          ]}
          onChange={pick}
        />
      </div>,
    )
    const trigger = document.querySelector('button') as HTMLButtonElement
    await act(async () => {
      trigger.focus()
      trigger.click()
    })
    const panel = document.querySelector('[role="listbox"]')
    expect(document.activeElement).toBe(panel)
    expect(panel?.parentElement?.parentElement).toBe(document.body)
    expect(panel?.className).toContain('rampx')
    expect(panel?.className).toContain('z-[70]')
    expect(panel?.getAttribute('style')).toContain(
      '--radix-popover-content-available-height',
    )
    expect(trigger.getAttribute('aria-expanded')).toBe('true')

    await act(async () =>
      panel?.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'End', bubbles: true }),
      ),
    )
    await act(async () =>
      panel?.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
      ),
    )
    expect(pick).toHaveBeenCalledWith('closed')

    await act(async () => {
      trigger.focus()
      trigger.click()
    })

    await act(async () =>
      document.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
      ),
    )
    expect(document.querySelector('[role="listbox"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('dismisses MultiMenu and Popover from outside pointer interaction', async () => {
    const close = vi.fn()
    await dom.render(
      <>
        <MultiMenu
          values={[]}
          options={[{ value: 'one', label: 'One' }]}
          onChange={close}
        />
        <Popover label="More">
          {(dismiss) => <button onClick={dismiss}>Done</button>}
        </Popover>
      </>,
    )
    const triggers = Array.from(document.querySelectorAll('button'))
    await act(async () => triggers[0]?.click())
    expect(document.querySelector('[aria-multiselectable]')).not.toBeNull()
    await act(async () =>
      document.dispatchEvent(new Event('pointerdown', { bubbles: true })),
    )
    expect(document.querySelector('[aria-multiselectable]')).toBeNull()

    await act(async () => triggers[1]?.click())
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    await act(async () =>
      document.dispatchEvent(new Event('pointerdown', { bubbles: true })),
    )
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })

  it('lets a menu consume Escape before closing the dialog stack', async () => {
    function StackFixture() {
      const [drawer, setDrawer] = useState(true)
      const [modal, setModal] = useState(true)
      return (
        <>
          <Drawer open={drawer} onClose={() => setDrawer(false)} title="Drawer">
            <Menu
              value={null}
              options={[{ value: 'one', label: 'One' }]}
              onChange={() => {}}
            />
          </Drawer>
          <Modal open={modal} onClose={() => setModal(false)} title="Modal">
            Modal content
          </Modal>
        </>
      )
    }

    HTMLElement.prototype.scrollIntoView = vi.fn()
    await dom.render(<StackFixture />)
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(2)

    const menuTrigger = document.querySelector(
      'button[aria-haspopup="listbox"]',
    ) as HTMLButtonElement
    await act(async () => {
      menuTrigger.focus()
      menuTrigger.click()
    })
    const menu = document.querySelector('[role="listbox"]')
    expect(menu).not.toBeNull()
    await act(async () =>
      menu?.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
      ),
    )
    expect(document.querySelector('[role="listbox"]')).toBeNull()
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(2)

    await act(async () =>
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })),
    )
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1)
    await act(async () =>
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })),
    )
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(0)
  })

  it('wraps Tab inside the top overlay and leaves the page behind alone', async () => {
    // jsdom lays nothing out, so every element reports no boxes; the trap
    // skips elements without boxes (display:none), so give them one.
    const rects = vi
      .spyOn(HTMLElement.prototype, 'getClientRects')
      .mockReturnValue([{}] as unknown as DOMRectList)
    await dom.render(
      <>
        <button>Behind</button>
        <Drawer open onClose={() => {}} title="Drawer">
          <button>First</button>
          <button>Last</button>
          <Modal open onClose={() => {}} title="Modal">
            <button>Inside</button>
          </Modal>
        </Drawer>
      </>,
    )
    const byText = (t: string) =>
      Array.from(document.querySelectorAll('button')).find(
        (b) => b.textContent === t,
      ) as HTMLButtonElement
    const [drawer, modal] = Array.from(
      document.querySelectorAll<HTMLElement>('[role="dialog"]'),
    )
    const tab = (el: HTMLElement, shiftKey = false) =>
      act(async () => {
        el.dispatchEvent(
          new KeyboardEvent('keydown', { key: 'Tab', shiftKey, bubbles: true }),
        )
      })
    const closeOf = (panel: HTMLElement | undefined) =>
      panel?.querySelector('button[aria-label="Close"]') as HTMLButtonElement

    // Drawer: Tab off its last control returns to its first (Close).
    const last = byText('Last')
    last.focus()
    await tab(last)
    expect(document.activeElement).toBe(closeOf(drawer))
    // Shift+Tab off the first lands on the last of the DRAWER's own
    // controls, never on the nested Modal's.
    await tab(closeOf(drawer), true)
    expect(document.activeElement).toBe(last)

    // Modal inside the drawer holds its own focus.
    const inside = byText('Inside')
    inside.focus()
    await tab(inside)
    expect(document.activeElement).toBe(closeOf(modal))
    expect(document.activeElement).not.toBe(byText('Behind'))
    rects.mockRestore()
  })
})
