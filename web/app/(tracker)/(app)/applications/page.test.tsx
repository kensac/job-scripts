// @vitest-environment jsdom
import { act } from 'react'
import { expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import ApplicationsPage from './page'
import {
  getSettings,
  listResumes,
  uploadResumePdf,
} from '@/lib/jobs/tracker/client'
import type { Resume } from '@/lib/jobs/tracker/types'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/app/(tracker)/components/background-panel', () => ({
  BackgroundPanel: () => null,
}))
vi.mock('@/lib/jobs/tracker/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/jobs/tracker/client')>()),
  getSettings: vi.fn(),
  listResumes: vi.fn(),
  uploadResumePdf: vi.fn(),
}))

const dom = domTest()

const PASTED: Resume = {
  id: 1,
  name: 'General',
  filename: null,
  chars: 1200,
  text: '',
  text_version_id: null,
  created_at: '2026-11-01T00:00:00Z',
  updated_at: '2026-11-01T00:00:00Z',
  has_pdf: false,
}

it('names a new PDF from its file after a row upload was cancelled', async () => {
  vi.mocked(listResumes).mockResolvedValue([PASTED])
  vi.mocked(getSettings).mockRejectedValue(new Error('offline'))
  vi.mocked(uploadResumePdf).mockResolvedValue({ ...PASTED, id: 2 })
  await dom.render(<ApplicationsPage />)
  // The row asks for its own PDF; the file dialog is closed without one,
  // which fires no change event.
  await dom.click('no file to attach · upload the PDF')
  await dom.click('Upload a PDF')
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  const file = new File(['%PDF'], 'Platform.pdf', { type: 'application/pdf' })
  Object.defineProperty(input, 'files', { value: [file], configurable: true })
  await act(async () => {
    input.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(uploadResumePdf).toHaveBeenCalledWith('Platform', file)
})
