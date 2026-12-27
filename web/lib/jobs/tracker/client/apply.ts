'use client'

import { readChunkedReportPage } from '../report-capture'
import {
  TrackerApiError,
  type ApplicationQuestion,
  type ApplicationView,
  type ApplyFill,
  type ApplyProblemReport,
  type ApplyProblemReportDetail,
  type ApplyProfile,
  type ApplyReport,
  type BackgroundEntry,
  type BackgroundEntryInput,
  type BackgroundPage,
  type RememberedAnswer,
  type Resume,
} from '../types'
import { call, toArray } from './request'

// ---- Application answers: resumes, writing style, per-job drafts --------
// All by presence: a 404 on the list or the view is an older deploy, and
// the surfaces that read them hide themselves.

export function listResumes(): Promise<Resume[]> {
  return call<{ resumes?: unknown }>('GET', '/user/resumes').then((r) =>
    toArray<Resume>(r?.resumes),
  )
}

// ---- Background: the person's write-ups of their own work ---------------

/** Every write-up, following the connection `first` at a time. A 404 is
 *  an API without the store; the caller hides the panel. */
export async function listBackground(
  first: number,
): Promise<BackgroundEntry[]> {
  const all: BackgroundEntry[] = []
  let after: string | null = null
  for (;;) {
    const q = new URLSearchParams({ first: String(first) })
    if (after) q.set('after', after)
    const page: BackgroundPage = await call<BackgroundPage>(
      'GET',
      `/user/background?${q}`,
    )
    all.push(...toArray<BackgroundEntry>(page.nodes))
    if (!page.page_info?.has_next_page || !page.page_info.end_cursor) return all
    after = page.page_info.end_cursor
  }
}

export function createBackground(
  entry: BackgroundEntryInput,
): Promise<BackgroundEntry> {
  return call<BackgroundEntry>('POST', '/user/background', entry)
}

export function replaceBackground(
  id: BackgroundEntry['id'],
  entry: BackgroundEntryInput,
): Promise<BackgroundEntry> {
  return call<BackgroundEntry>(
    'PUT',
    `/user/background/${encodeURIComponent(String(id))}`,
    entry,
  )
}

export function deleteBackground(id: BackgroundEntry['id']): Promise<unknown> {
  return call('DELETE', `/user/background/${encodeURIComponent(String(id))}`)
}

function resumePath(id: Resume['id']): string {
  return `/user/resumes/${encodeURIComponent(String(id))}`
}

/** A write answers with an id; the caller wants the row, read back. */
async function savedResume(id: Resume['id']): Promise<Resume> {
  const resumes = await listResumes()
  const saved = resumes.find((resume) => resume.id === id)
  if (!saved)
    throw new TrackerApiError(
      'MISSING_RESUME',
      'the saved resume is unavailable',
      404,
    )
  return saved
}

interface ResumeTextInfo {
  version_id: string | null
  chars: number
  part_count: number
  updated_at: string
}

const RESUME_TEXT_PART_CHARS = 16_384

function* textParts(value: string): Generator<string> {
  let offset = 0
  while (offset < value.length) {
    let end = Math.min(offset + RESUME_TEXT_PART_CHARS, value.length)
    const last = value.charCodeAt(end - 1)
    if (end < value.length && last >= 0xd800 && last <= 0xdbff) end--
    yield value.slice(offset, end)
    offset = end
  }
}

async function sendResumeTextParts(
  path: string,
  value: string,
): Promise<{
  part_count: number
  chars: number
}> {
  let partCount = 0
  let chars = 0
  for (const part of textParts(value)) {
    chars += Array.from(part).length
    const index = partCount++
    await call('PUT', `${path}/parts/${index}`, new Blob([part]))
  }
  return { part_count: partCount, chars }
}

function textFingerprint(value: string): string {
  let hash = 2166136261
  for (let index = 0; index < value.length; index++)
    hash = Math.imul(hash ^ value.charCodeAt(index), 16777619) >>> 0
  return `${value.length}:${hash}`
}

async function transferResumeText<T>(
  key: string,
  startPath: string,
  versionPath: (id: string) => string,
  value: string,
  completeBody: Record<string, unknown>,
): Promise<T> {
  const saved = typeof localStorage === 'undefined' ? null : localStorage
  let versionId = saved?.getItem(key) ?? null
  for (let attempt = 0; attempt < 2; attempt++) {
    if (!versionId) {
      versionId = (await call<{ id: string }>('POST', startPath)).id
      saved?.setItem(key, versionId)
    }
    const path = versionPath(versionId)
    try {
      const size = await sendResumeTextParts(path, value)
      const result = await call<T>('POST', `${path}/complete`, {
        ...completeBody,
        ...size,
      })
      saved?.removeItem(key)
      return result
    } catch (error) {
      if (
        attempt === 0 &&
        error instanceof TrackerApiError &&
        (error.status === 404 || error.code === 'PART_CHANGED')
      ) {
        saved?.removeItem(key)
        versionId = null
        continue
      }
      throw error
    }
  }
  throw new TrackerApiError(
    'UPLOAD_FAILED',
    'the text upload could not resume',
    409,
  )
}

export async function loadResumeText(id: Resume['id']): Promise<{
  text: string
  updated_at: string
}> {
  const path = `${resumePath(id)}/text`
  for (let attempt = 0; attempt < 2; attempt++) {
    const info = await call<ResumeTextInfo>('GET', path)
    const parts: string[] = []
    for (let index = 0; index < info.part_count; index++) {
      const partPath = info.version_id
        ? `/user/resume-text-versions/${encodeURIComponent(info.version_id)}/parts/${index}`
        : `${path}/parts/${index}`
      const part = await call<{ text: string }>('GET', partPath)
      parts.push(part.text)
    }
    if (info.version_id)
      return { text: parts.join(''), updated_at: info.updated_at }
    const current = await call<ResumeTextInfo>('GET', path)
    if (current.version_id === null && current.updated_at === info.updated_at)
      return { text: parts.join(''), updated_at: info.updated_at }
  }
  throw new TrackerApiError(
    'RESUME_CHANGED',
    'the resume changed while loading; open it again',
    409,
  )
}

export async function createResumeText(
  name: string,
  value: string,
): Promise<Resume> {
  const completed = await transferResumeText<{ resume_id: number }>(
    `resume-text:new:${name}:${textFingerprint(value)}`,
    '/user/resume-text-versions',
    (id) => `/user/resume-text-versions/${id}`,
    value,
    { name },
  )
  return savedResume(completed.resume_id)
}

export async function saveResumeText(
  id: Resume['id'],
  value: string,
  baseUpdatedAt: string,
): Promise<Resume> {
  const path = resumePath(id)
  await transferResumeText<ResumeTextInfo>(
    `resume-text:edit:${id}:${baseUpdatedAt}:${textFingerprint(value)}`,
    `${path}/text-versions`,
    (versionId) => `${path}/text-versions/${versionId}`,
    value,
    { base_updated_at: baseUpdatedAt },
  )
  return savedResume(id)
}

interface ResumeUploadState {
  id: string
  status: 'receiving' | 'processing' | 'failed' | 'ready'
  size: number
  received_size: number
  next_part: number
  completed_resume_id: number | null
  error: string | null
}

const RESUME_PART_BYTES = 1024 * 1024

async function fileFingerprint(file: File): Promise<string> {
  let chain = new Uint8Array(32)
  for (let offset = 0; offset < file.size; offset += RESUME_PART_BYTES) {
    const part = await file
      .slice(offset, offset + RESUME_PART_BYTES)
      .arrayBuffer()
    const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', part))
    const pair = new Uint8Array(64)
    pair.set(chain)
    pair.set(digest, 32)
    chain = new Uint8Array(await crypto.subtle.digest('SHA-256', pair))
  }
  return Array.from(chain, (byte) => byte.toString(16).padStart(2, '0')).join(
    '',
  )
}

/** Retry an interrupted transfer when the same file is selected again. */
export async function uploadResumePdf(
  name: string,
  file: File,
): Promise<Resume> {
  const key = `resume-upload:${name}:${file.name}:${file.size}:${await fileFingerprint(file)}`
  const savedId = localStorage.getItem(key)
  let state: ResumeUploadState | null = null
  if (savedId) {
    try {
      state = await call<ResumeUploadState>(
        'GET',
        `/user/resume-uploads/${encodeURIComponent(savedId)}`,
      )
    } catch (error) {
      if (!(error instanceof TrackerApiError) || error.status !== 404)
        throw error
      localStorage.removeItem(key)
    }
  }
  if (!state) {
    state = await call<ResumeUploadState>('POST', '/user/resume-uploads', {
      name,
      filename: file.name,
      size: file.size,
    })
    localStorage.setItem(key, state.id)
  }
  const path = `/user/resume-uploads/${encodeURIComponent(state.id)}`
  if (state.status === 'receiving') {
    for (
      let index = state.next_part;
      index * RESUME_PART_BYTES < file.size;
      index++
    ) {
      const offset = index * RESUME_PART_BYTES
      state = await call<ResumeUploadState>(
        'PUT',
        `${path}/parts/${index}`,
        file.slice(offset, offset + RESUME_PART_BYTES),
      )
    }
  }
  if (state.status === 'receiving' || state.status === 'failed') {
    state = await call<ResumeUploadState>('POST', `${path}/complete`)
  }
  while (state.status === 'processing') {
    await new Promise((resolve) => setTimeout(resolve, 1000))
    state = await call<ResumeUploadState>('GET', path)
  }
  if (state.status !== 'ready' || state.completed_resume_id === null) {
    throw new TrackerApiError(
      'PROCESSING_FAILED',
      state.error ?? 'could not read this PDF; select it again to retry',
      409,
    )
  }
  const result = await savedResume(state.completed_resume_id)
  localStorage.removeItem(key)
  return result
}
export function renameResume(
  id: number | string,
  name: string,
): Promise<Resume> {
  return call('PATCH', resumePath(id), { name })
}
export function deleteResume(id: number | string): Promise<unknown> {
  return call('DELETE', resumePath(id))
}

function applicationPath(jobId: number | string): string {
  return `/user/jobs/${encodeURIComponent(String(jobId))}/application`
}

export function getApplication(
  jobId: number | string,
): Promise<ApplicationView> {
  return call<ApplicationView>('GET', applicationPath(jobId)).then((v) => ({
    ...v,
    questions: toArray<ApplicationQuestion>(v?.questions).map((q) => ({
      ...q,
      turns: toArray(q.turns),
    })),
    resumes: toArray(v?.resumes),
  }))
}
export function addApplicationQuestion(
  jobId: number | string,
  body: { question: string; required?: boolean },
): Promise<ApplicationQuestion> {
  return call('POST', `${applicationPath(jobId)}/questions`, body)
}
export function deleteApplicationQuestion(
  jobId: number | string,
  key: string,
): Promise<unknown> {
  return call(
    'DELETE',
    `${applicationPath(jobId)}/questions/${encodeURIComponent(key)}`,
  )
}
/** Starts the draft task (202 {task_id}); the application view is
 *  reloaded when the task finishes. refresh re-reads the form. */
export function draftApplication(
  jobId: number | string,
  body: { resume_id?: number | string; keys?: string[]; refresh?: boolean },
): Promise<{ task_id: string }> {
  return call('POST', `${applicationPath(jobId)}/draft`, body)
}
export function putApplicationAnswer(
  jobId: number | string,
  key: string,
  draft: string,
): Promise<ApplicationQuestion> {
  return call(
    'PUT',
    `${applicationPath(jobId)}/answers/${encodeURIComponent(key)}`,
    { draft },
  )
}
/** Synchronous, a few seconds: the model rewrites one draft to an
 *  instruction and the turn is recorded. */
export function refineApplicationAnswer(
  jobId: number | string,
  key: string,
  body: { instruction: string; resume_id?: number | string },
): Promise<ApplicationQuestion> {
  return call(
    'POST',
    `${applicationPath(jobId)}/answers/${encodeURIComponent(key)}/refine`,
    body,
  )
}

// ---- Assisted apply: profile, answer bank, fills and problem reports ----
// A 404 on any of these is an older deploy; the pages show not-served.

export function getProfile(): Promise<ApplyProfile> {
  return call('GET', '/user/profile')
}
/** Whole object replaced. */
export function putProfile(profile: ApplyProfile): Promise<ApplyProfile> {
  return call('PUT', '/user/profile', profile)
}
export function listAnswers(): Promise<RememberedAnswer[]> {
  return call<{ answers?: unknown }>('GET', '/user/answers').then((r) =>
    toArray<RememberedAnswer>(r?.answers),
  )
}
export function putAnswer(
  id: number,
  value: string,
): Promise<RememberedAnswer> {
  return call('PUT', `/user/answers/${id}`, { value })
}
export function deleteAnswer(id: number): Promise<unknown> {
  return call('DELETE', `/user/answers/${id}`)
}
export function getApplyReport(): Promise<ApplyReport> {
  return call<ApplyReport>('GET', '/user/apply/report').then((r) => ({
    forms_submitted: r?.forms_submitted ?? 0,
    fields: r?.fields ?? 0,
    filled_unchanged: r?.filled_unchanged ?? 0,
    by_rung: r?.by_rung ?? {},
    most_often_blank: toArray(r?.most_often_blank),
    most_often_corrected: toArray(r?.most_often_corrected),
  }))
}
export function listFills(limit: number): Promise<ApplyFill[]> {
  return call<{ fills?: unknown }>(
    'GET',
    `/user/apply/fills?limit=${limit}`,
  ).then((r) => toArray<ApplyFill>(r?.fills))
}
export function listApplyReports(limit: number): Promise<ApplyProblemReport[]> {
  return call<{ reports?: unknown }>(
    'GET',
    `/user/apply/reports?limit=${limit}`,
  ).then((r) => toArray<ApplyProblemReport>(r?.reports))
}
export function getApplyProblemReport(
  id: number | string,
): Promise<ApplyProblemReportDetail> {
  const path = `/user/apply/reports/${encodeURIComponent(String(id))}`
  return call<ApplyProblemReportDetail>('GET', path).then(async (report) => {
    if (report.page != null) return report
    const page = await readChunkedReportPage<
      NonNullable<ApplyProblemReportDetail['page']>
    >(report.chunk_count ?? 0, async (index) => {
      const chunk = await call<{ data: string }>(
        'GET',
        `${path}/chunks/${index}`,
      )
      return chunk.data
    })
    return { ...report, page }
  })
}
