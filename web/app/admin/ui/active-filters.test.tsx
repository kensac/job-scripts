// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { domTest } from '@/tests/dom'
import { ActiveFilters, Menu, Toolbar } from './kit'

vi.mock('next/navigation', () => ({ usePathname: () => '/' }))

describe('active filters', () => {
  const dom = domTest()

  it('leaves an unfiltered table free of empty controls', async () => {
    await dom.render(<ActiveFilters filters={[]} />)
    expect(document.querySelector('button')).toBeNull()
    expect(document.body.textContent).not.toContain('Filtered by')
  })

  it('names each removal and removes only the selected constraint', async () => {
    const source = vi.fn()
    const status = vi.fn()
    await dom.render(
      <ActiveFilters
        filters={[
          { key: 'source', label: 'Source: Stripe', onRemove: source },
          { key: 'status', label: 'Status: Not Applied', onRemove: status },
        ]}
      />,
    )
    const button = document.querySelector<HTMLButtonElement>(
      '[aria-label="Remove filter: Source: Stripe"]',
    )!
    await act(async () => button.click())
    expect(source).toHaveBeenCalledOnce()
    expect(status).not.toHaveBeenCalled()
    expect(button.textContent).toContain('Source: Stripe')
  })

  it('keeps filter controls separate from actions without resetting their state', async () => {
    const change = vi.fn()
    await dom.render(
      <Toolbar
        search="engineer"
        onSearch={change}
        filters={<input aria-label="Example criterion" defaultValue="Stripe" />}
        filterCount={1}
      >
        <button>Add job</button>
      </Toolbar>,
    )
    const trigger =
      document.querySelector<HTMLButtonElement>('[aria-controls]')!
    const region = document.getElementById(
      trigger.getAttribute('aria-controls')!,
    )!
    expect(region.hidden).toBe(true)
    expect(trigger.textContent).toContain('Filters1')
    await act(async () => trigger.click())
    expect(trigger.getAttribute('aria-expanded')).toBe('true')
    expect(region.hidden).toBe(false)
    const field = region.querySelector('input')!
    field.value = 'Ramp'
    await act(async () => trigger.click())
    await act(async () => trigger.click())
    expect(field.value).toBe('Ramp')
    expect(document.querySelector('input')?.value).toBe('engineer')
    expect(change).not.toHaveBeenCalled()
  })

  it('closes portaled menus when their filter region is collapsed', async () => {
    await dom.render(
      <Toolbar
        search=""
        onSearch={() => {}}
        filters={
          <Menu
            value={null}
            onChange={() => {}}
            placeholder="Choose source"
            options={[{ value: 'stripe', label: 'Stripe' }]}
          />
        }
      />,
    )
    await dom.click('Filters')
    await dom.click('Choose source')
    expect(document.querySelector('[role="listbox"]')).not.toBeNull()
    await dom.click('Filters')
    expect(document.querySelector('[role="listbox"]')).toBeNull()
    await dom.click('Filters')
    expect(document.querySelector('[role="listbox"]')).toBeNull()
  })
})
