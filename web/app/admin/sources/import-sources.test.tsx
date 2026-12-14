// @vitest-environment jsdom
import { act } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { importInput, SourceImportDrawer } from './import-sources'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })

const report = [
  {
    name: 'Acme Robotics',
    label: 'vc:a16z',
    status: 'resolved',
    new_url: 'https://boards-api.greenhouse.io/v1/boards/acme/jobs',
  },
  { name: 'Nowhere', label: '', status: 'unresolved', new_url: null },
]

const outcome = (applied: boolean) => ({
  applied,
  counts: { create: 1, duplicate: 1, refused: { UNRESOLVED: 1 } },
  bundle: {
    name: 'VC',
    created: true,
    added: ['greenhouse_acme_robotics'],
    followed_by: [],
  },
  rows: [
    {
      name: 'greenhouse_acme_robotics',
      listings_url: 'https://boards-api.greenhouse.io/v1/boards/acme/jobs',
      outcome: applied ? 'created' : 'would_create',
      source: 'greenhouse_acme_robotics',
      source_active: true,
      code: null,
      message: null,
    },
    {
      name: 'greenhouse_acme_eu',
      listings_url: 'https://boards-api.greenhouse.io/v1/boards/ACME/jobs',
      outcome: 'duplicate',
      source: 'old_acme',
      source_active: false,
      code: null,
      message: null,
    },
    {
      name: 'Nowhere',
      listings_url: null,
      outcome: 'refused',
      source: null,
      source_active: null,
      code: 'UNRESOLVED',
      message: 'no ATS board found',
    },
  ],
})

/** Sets a controlled field the way typing does, so React sees the change. */
async function type(id: string, value: string) {
  const el = document.getElementById(id) as
    HTMLInputElement | HTMLTextAreaElement
  const setter = Object.getOwnPropertyDescriptor(
    Object.getPrototypeOf(el),
    'value',
  )?.set
  await act(async () => {
    setter?.call(el, value)
    el.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

function field(label: string): string {
  const el = Array.from(document.querySelectorAll('label')).find(
    (l) => l.textContent === label,
  )
  if (!el) throw new Error(`Missing field: ${label}`)
  return el.htmlFor
}

async function body(call: unknown[]): Promise<Record<string, unknown>> {
  return JSON.parse(await (call[0] as Request).text())
}

describe('the input', () => {
  it('reads a resolver report as a report and anything else as rows', () => {
    expect(importInput(JSON.stringify(report))).toEqual({ report })
    const rows = [{ name: 'a', listings_url: 'https://x.test', company: 'A' }]
    expect(importInput(JSON.stringify(rows))).toEqual({ rows })
    expect(importInput('{"name": "a"}')).toBeNull()
    expect(importInput('[]')).toBeNull()
    expect(importInput('not json')).toBeNull()
  })
})

describe('the import drawer', () => {
  const dom = domTest()

  it('previews, then applies exactly what it previewed', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(json(outcome(false)))
      .mockResolvedValueOnce(json(outcome(true)))
    vi.stubGlobal('fetch', fetch)
    const onImported = vi.fn()
    await dom.render(
      <SourceImportDrawer open onClose={() => {}} onImported={onImported} />,
    )
    await type(field('Or paste it'), JSON.stringify(report))
    await type(field('Bundle'), '  VC ')
    await dom.click('Preview')

    expect(await body(fetch.mock.calls[0])).toEqual({
      report,
      bundle: 'VC',
      title_pattern: null,
      dry_run: true,
    })
    const text = dom.text()
    expect(text).toContain('Would add')
    expect(text).toContain('Already read by old_acme, switched off')
    expect(text).toContain('UNRESOLVED')
    expect(text).toContain('no ATS board found')
    expect(text).toContain('Creates the bundle VC with 1 source')
    expect(onImported).not.toHaveBeenCalled()

    await dom.click('Add 1 source')

    expect(await body(fetch.mock.calls[1])).toEqual({
      report,
      bundle: 'VC',
      title_pattern: null,
      dry_run: false,
    })
    expect(dom.text()).toContain('1 source was added, switched on.')
    expect(onImported).toHaveBeenCalledOnce()
  })

  it('asks for a new preview once the input changes', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(json(outcome(false)))),
    )
    await dom.render(
      <SourceImportDrawer open onClose={() => {}} onImported={() => {}} />,
    )
    await type(field('Or paste it'), JSON.stringify(report))
    await dom.click('Preview')
    expect(dom.text()).toContain('Add 1 source')

    await type(field('Title pattern'), 'engineer')

    expect(dom.text()).not.toContain('Add 1 source')
    expect(dom.text()).not.toContain('Would add')
  })

  it('shows a refused request as a failure, never as an empty preview', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          json(
            { detail: { code: 'FORBIDDEN', message: 'admin group required' } },
            403,
          ),
        ),
      ),
    )
    await dom.render(
      <SourceImportDrawer open onClose={() => {}} onImported={() => {}} />,
    )
    await type(field('Or paste it'), JSON.stringify(report))
    await dom.click('Preview')
    await act(async () => {})

    expect(dom.text()).toContain('admin group required')
    expect(dom.text()).not.toContain('Would add')
  })
})
