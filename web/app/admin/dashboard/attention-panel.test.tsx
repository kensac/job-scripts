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

function health(open: unknown[], ok = true) {
  vi.stubGlobal(
    'fetch',
    vi.fn(() =>
      Promise.resolve({
        ok,
        status: ok ? 200 : 502,
        json: async () => ({ open, recently_resolved: [], content_mix: [] }),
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
})
