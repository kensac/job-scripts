// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { AttentionPanel } from './attention-panel'

const quiet = {
  alerts_critical: 0,
  alerts_warning: 0,
  reports_open: 0,
  list_feedback_open: 0,
  source_requests_open: 0,
}

const alert = (kind: string, severity: string, subject: string) => ({
  id: Math.random(),
  kind,
  subject,
  subject_kind: 'source',
  severity,
  message: `${subject}: ${kind}`,
  first_seen: new Date().toISOString(),
  last_seen: new Date().toISOString(),
  resolved_at: null,
})

function health(open: unknown[], ok = true, recently_resolved: unknown[] = []) {
  vi.stubGlobal(
    'fetch',
    vi.fn(() =>
      Promise.resolve({
        ok,
        status: ok ? 200 : 502,
        json: async () => ({ open, recently_resolved, content_mix: [] }),
      }),
    ),
  )
}

describe('the needs-attention panel', () => {
  const dom = domTest()
  const text = () => document.body.textContent ?? ''

  it('says all clear only when both reads succeeded and nothing is open', async () => {
    health([])
    await dom.render(
      <AttentionPanel
        attention={quiet}
        attentionFailed={false}
        reloadKey={0}
      />,
    )
    expect(text()).toContain('Nothing needs you')
  })

  it('never says all clear when the alerts could not be read', async () => {
    health([], false)
    await dom.render(
      <AttentionPanel
        attention={quiet}
        attentionFailed={false}
        reloadKey={0}
      />,
    )
    expect(text()).not.toContain('Nothing needs you')
  })

  it('lists critical alerts one by one and folds warnings by kind', async () => {
    health([
      alert('ingest_failing', 'critical', 'acme'),
      ...['a', 'b', 'c'].map((s) => alert('source_switched_off', 'warning', s)),
    ])
    await dom.render(
      <AttentionPanel
        attention={{ ...quiet, reports_open: 2 }}
        attentionFailed={false}
        reloadKey={0}
      />,
    )
    expect(text()).toContain('acme: ingest_failing')
    // Folded: the kind and its count, not each warning.
    expect(text()).toContain('Source switched off')
    expect(text()).not.toContain('a: source_switched_off')
    expect(text()).toContain('2 open reports')
  })

  it('folds resolved alerts behind a counted disclosure, as rows like the open ones', async () => {
    const ago = (h: number) => new Date(Date.now() - h * 3600_000).toISOString()
    const resolved = (kind: string, subject: string, h: number) => ({
      ...alert(kind, 'warning', subject),
      message: `${subject}: ${kind} ${'and a long explanation '.repeat(12)}`,
      resolved_at: ago(h),
    })
    health([alert('ingest_failing', 'critical', 'acme')], true, [
      resolved('extraction_failing', 'jobs.example', 2),
      resolved('source_switched_off', 'b', 5),
      resolved('source_switched_off', 'c', 6),
    ])
    await dom.render(
      <AttentionPanel
        attention={quiet}
        attentionFailed={false}
        reloadKey={0}
      />,
    )
    const toggle = Array.from(document.querySelectorAll('button')).find((b) =>
      b.textContent?.startsWith('Resolved in the last 7 days'),
    )!
    expect(toggle.textContent).toContain('3')
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(text()).not.toContain('jobs.example: extraction_failing')

    await dom.click(toggle.textContent!.trim())
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    const list = document.getElementById(toggle.getAttribute('aria-controls')!)
    expect(list).not.toBeNull()
    // A kind that cleared once is its own row: badge, message cut with the
    // whole in its tooltip, and when, exactly in the tooltip.
    const message = Array.from(list!.querySelectorAll('[title]')).find((el) =>
      el.textContent?.startsWith('jobs.example: extraction_failing'),
    )!
    expect(message.getAttribute('title')).toBe(message.textContent)
    expect(list!.textContent).toContain('resolved 2h 0m ago')
    expect(list!.querySelector('time')?.getAttribute('title')).toBeTruthy()
    // A kind that cleared twice folds like open warnings do.
    expect(list!.textContent).toContain('Source switched off')
    expect(list!.textContent).not.toContain('b: source_switched_off')
    // The drip-feed action belongs to an open alert only.
    expect(list!.textContent).not.toContain('Drip-feed')
    // Open or closed holds for the session.
    expect(sessionStorage.getItem('admin.attention.resolved-open')).toBe('1')
  })
})
