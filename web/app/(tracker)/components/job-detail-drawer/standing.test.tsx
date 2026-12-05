// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { domTest } from '@/tests/dom'
import type { JobDetail } from '@/lib/jobs/tracker/types'
import { ApplicationStanding } from './standing'

const dom = domTest()
const job = { url: 'https://jobs.example.com/1' } as JobDetail['job']

it('renders nothing when the API does not say', async () => {
  await dom.render(<ApplicationStanding detail={{ job }} />)
  expect(dom.text()).toBe('')
})

it('offers Apply, as the posting itself, when there is no application', async () => {
  await dom.render(<ApplicationStanding detail={{ job, application: null }} />)
  expect(dom.text()).toContain('Not applied yet')
  const apply = document.querySelector('a') as HTMLAnchorElement
  expect(apply.href).toBe('https://jobs.example.com/1')
  expect(apply.target).toBe('_blank')
})

it('says the stage and leads to the application in the pipeline', async () => {
  await dom.render(
    <ApplicationStanding
      detail={{
        job,
        application: {
          application_id: 42,
          stage: 'interviewing',
          event_count: 2,
          last_event_at: '2026-11-03T12:00:00Z',
        },
      }}
    />,
  )
  expect(dom.text()).toContain('Interviewing')
  expect(dom.text()).toContain('2 messages, the last on Nov 3, 2026')
  const link = document.querySelector('a') as HTMLAnchorElement
  expect(link.getAttribute('href')).toBe('/pipeline?id=42')
})
