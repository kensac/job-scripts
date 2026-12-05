import { afterEach, expect, it, vi } from 'vitest'
import { createResumeText, loadResumeText, uploadResumePdf } from './client'

vi.mock('posthog-js', () => ({ default: { capture: vi.fn() } }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

it('resumes at the first unconfirmed part after a network failure', async () => {
  const saved = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => saved.get(key) ?? null,
    setItem: (key: string, value: string) => saved.set(key, value),
    removeItem: (key: string) => saved.delete(key),
  })
  let failed = false
  const sent: number[] = []
  const state = (next_part: number, status = 'receiving') => ({
    id: '11111111-1111-4111-8111-111111111111',
    status,
    size: 1024 * 1024 + 3,
    received_size: next_part * 1024 * 1024,
    next_part,
    completed_resume_id: status === 'ready' ? 9 : null,
    error: null,
  })
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/user/resume-uploads') && init?.method === 'POST')
      return Response.json(state(0))
    if (url.endsWith('/parts/0')) {
      sent.push(0)
      return Response.json(state(1))
    }
    if (url.endsWith('/parts/1')) {
      sent.push(1)
      if (!failed) {
        failed = true
        throw new Error('connection lost')
      }
      return Response.json(state(2))
    }
    if (url.endsWith('/complete')) return Response.json(state(2, 'ready'))
    if (url.endsWith('/user/resumes'))
      return Response.json({ resumes: [{ id: 9, name: 'master' }] })
    return Response.json(state(1))
  })
  vi.stubGlobal('fetch', fetcher)
  const file = new File([new Uint8Array(1024 * 1024 + 3)], 'master.pdf')
  await expect(uploadResumePdf('master', file)).rejects.toMatchObject({
    code: 'NETWORK',
  })
  expect(saved.size).toBe(1)
  await expect(uploadResumePdf('master', file)).resolves.toMatchObject({
    id: 9,
  })
  expect(sent).toEqual([0, 1, 1])
  expect(saved.size).toBe(0)
})

it('does not resume a different PDF with the same metadata', async () => {
  const saved = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => saved.get(key) ?? null,
    setItem: (key: string, value: string) => saved.set(key, value),
    removeItem: (key: string) => saved.delete(key),
  })
  let starts = 0
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/user/resume-uploads') && init?.method === 'POST') {
        starts++
        return Response.json({ id: `upload-${starts}`, status: 'receiving' })
      }
      if (url.endsWith('/parts/0')) throw new Error('connection lost')
      throw new Error(`unexpected request: ${url}`)
    }),
  )
  const first = new File(['abc'], 'master.pdf', { lastModified: 1 })
  const second = new File(['xyz'], 'master.pdf', { lastModified: 1 })
  await expect(uploadResumePdf('master', first)).rejects.toMatchObject({
    code: 'NETWORK',
  })
  await expect(uploadResumePdf('master', second)).rejects.toMatchObject({
    code: 'NETWORK',
  })
  expect(starts).toBe(2)
  expect(saved.size).toBe(2)
})

it('sends complete pasted text in parts and loads it only when requested', async () => {
  const saved = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => saved.get(key) ?? null,
    setItem: (key: string, value: string) => saved.set(key, value),
    removeItem: (key: string) => saved.delete(key),
  })
  const id = '22222222-2222-4222-8222-222222222222'
  const value = 'a'.repeat(16_383) + '🧭' + 'b'.repeat(40_000)
  const received = new Map<number, string>()
  let completed: { chars: number; part_count: number } | null = null
  let interrupted = false
  let starts = 0
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/user/resume-text-versions') && init?.method === 'POST') {
      starts++
      return Response.json({ id })
    }
    if (
      url.includes(`/user/resume-text-versions/${id}/parts/`) &&
      init?.method === 'PUT'
    ) {
      const index = Number(url.split('/').at(-1))
      if (index === 1 && !interrupted) {
        interrupted = true
        throw new Error('connection lost')
      }
      received.set(index, await (init?.body as Blob).text())
      return Response.json({ text: received.get(index) })
    }
    if (url.endsWith(`/user/resume-text-versions/${id}/complete`)) {
      completed = JSON.parse(String(init?.body))
      return Response.json({ resume_id: 9 })
    }
    if (url.endsWith('/user/resumes'))
      return Response.json({ resumes: [{ id: 9, name: 'master' }] })
    if (url.endsWith('/user/resumes/9/text'))
      return Response.json({
        version_id: id,
        chars: [...value].length,
        part_count: received.size,
        updated_at: '2026-10-11T00:00:00Z',
      })
    if (url.includes(`/user/resume-text-versions/${id}/parts/`)) {
      const index = Number(url.split('/').at(-1))
      return Response.json({ text: received.get(index) })
    }
    throw new Error(`unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', fetcher)
  await expect(createResumeText('master', value)).rejects.toMatchObject({
    code: 'NETWORK',
  })
  expect(saved.size).toBe(1)
  await expect(createResumeText('master', value)).resolves.toMatchObject({
    id: 9,
  })
  expect(starts).toBe(1)
  expect(saved.size).toBe(0)
  expect([...received.values()].join('')).toBe(value)
  expect(completed).toMatchObject({
    chars: [...value].length,
    part_count: received.size,
  })
  await expect(loadResumeText(9)).resolves.toMatchObject({ text: value })
})
