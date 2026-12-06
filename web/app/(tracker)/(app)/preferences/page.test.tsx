// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import {
  authorizeGmail,
  getGmailStatus,
  getSettings,
} from '@/lib/jobs/tracker/client'
import type { GmailStatus, TrackerSettings } from '@/lib/jobs/tracker/types'
import PreferencesPage from './page'

vi.mock('@/lib/jobs/tracker/client', () => ({
  getSettings: vi.fn(),
  getGmailStatus: vi.fn(),
  putSettings: vi.fn(),
  runAllFilters: vi.fn(),
  authorizeGmail: vi.fn(),
  disconnectGmail: vi.fn(),
}))

const settings = {
  column_layout: null,
  prefs: {},
  bypass_sponsorship_filter: true,
  email_digest: false,
} as unknown as TrackerSettings

const dom = domTest()

it('says a failed read failed rather than rendering default switches', async () => {
  vi.mocked(getSettings).mockRejectedValue(new Error('down'))
  vi.mocked(getGmailStatus).mockResolvedValue({
    available: false,
  } as GmailStatus)

  await dom.render(<PreferencesPage />)
  expect(dom.text()).toContain('Could not load your preferences.')
  expect(dom.text()).not.toContain('Daily digest')
})

it('keeps the Gmail row when its read fails, saying so', async () => {
  vi.mocked(getSettings).mockResolvedValue(settings)
  vi.mocked(getGmailStatus).mockResolvedValue({
    read_failed: true,
  } as GmailStatus)

  await dom.render(<PreferencesPage />)
  expect(dom.text()).toContain('Could not load your Gmail connection')
  expect(dom.text()).toContain('Daily digest')
})

it('offers a reset only when a layout is saved', async () => {
  vi.mocked(getSettings).mockResolvedValue(settings)
  vi.mocked(getGmailStatus).mockResolvedValue({
    available: false,
  } as GmailStatus)

  await dom.render(<PreferencesPage />)
  const reset = [...document.querySelectorAll('button')].find((b) =>
    b.textContent?.includes('Reset to default'),
  )
  expect(reset?.disabled).toBe(true)
})

it('connects Gmail through the callback the server names, whatever the origin', async () => {
  vi.mocked(getSettings).mockResolvedValue(settings)
  vi.mocked(getGmailStatus).mockResolvedValue({
    available: true,
    connected: false,
  } as GmailStatus)
  // Never answers, so the page does not try to leave for Google.
  vi.mocked(authorizeGmail).mockReturnValue(new Promise(() => {}))

  await dom.render(<PreferencesPage />)
  await dom.click('Connect Gmail')
  // No redirect of the page's choosing: the server sends consent back to
  // the one callback under JOBTRACKER_PUBLIC_URL.
  expect(authorizeGmail).toHaveBeenCalledWith()
})
