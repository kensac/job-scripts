'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { FileText, Plus, Trash2, Upload } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  Hint,
  Input,
  LoadState,
  PageHeader,
  Panel,
  PanelHead,
  Skeleton,
  SubLine,
  SwitchRow,
  Tag,
  TextArea,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import {
  createResumeText,
  deleteResume,
  getSettings,
  listResumes,
  loadResumeText,
  renameResume,
  putSettings,
  saveResumeText,
  uploadResumePdf,
} from '@/lib/jobs/tracker/client'
import { TrackerApiError, type Resume } from '@/lib/jobs/tracker/types'
import { BackgroundPanel } from '@/app/(tracker)/components/background-panel'
import { BASE_PATH } from '@/lib/base-path'

/**
 * What the application drafts are written from: the resumes kept on the
 * account (pasted text, or a PDF stored and read server-side), the
 * person's background write-ups (BackgroundPanel), and the writing style
 * the drafts should read in. Each by
 * presence: a deploy without resumes (404) shows the not-served state,
 * and the style editor renders only when settings carry writing_style.
 */

function errorSentence(e: unknown): string {
  if (e instanceof TrackerApiError) {
    switch (e.code) {
      case 'NO_TEXT':
        return 'that file or paste had no readable text'
      case 'INVALID_PDF':
        return 'that file is not a PDF we can read'
      case 'TOO_MANY_RESUMES':
        return e.message || 'you are at the resume limit; remove one first'
      default:
        return e.message
    }
  }
  return 'something went wrong'
}

export default function ApplicationsPage() {
  const [resumes, setResumes] = useState<Resume[] | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [name, setName] = useState('')
  const [text, setText] = useState('')
  const [saving, setSaving] = useState(false)
  const [open, setOpen] = useState<Resume['id'] | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const [style, setStyle] = useState<string | null | undefined>(undefined)
  // prefs.auto_draft: the hourly sweep that drafts every missing answer
  // on the board ahead of time. Absent means on. Written over a fresh
  // read of prefs, like every other prefs key (the jsonb is shared).
  const [autoDraft, setAutoDraft] = useState<boolean | null>(null)
  const [autoDraftSaving, setAutoDraftSaving] = useState(false)
  const [defaultStyle, setDefaultStyle] = useState<string | null>(null)
  const [styleDraft, setStyleDraft] = useState('')
  const [styleSaving, setStyleSaving] = useState(false)

  const load = useCallback(() => {
    listResumes()
      .then((r) => {
        setResumes(r)
        setState('ok')
      })
      .catch((e: unknown) =>
        setState(
          e instanceof TrackerApiError && (e.status === 404 || e.status === 405)
            ? 'missing'
            : 'error',
        ),
      )
    getSettings()
      .then((s) => {
        if ('writing_style' in s) {
          setStyle(s.writing_style ?? null)
          setStyleDraft(s.writing_style ?? '')
          if (typeof s.default_style === 'string' && s.default_style)
            setDefaultStyle(s.default_style)
          const prefs = (s.prefs ?? {}) as Record<string, unknown>
          setAutoDraft(prefs.auto_draft !== false)
        } else setStyle(null)
      })
      .catch(() => setStyle(null))
  }, [])
  useEffect(load, [load])

  const save = (result: Promise<Resume>) => {
    setSaving(true)
    result
      .then((row) => {
        setResumes((prev) => {
          const rest = (prev ?? []).filter((r) => r.name !== row.name)
          return [row, ...rest]
        })
        setName('')
        setText('')
        toast.success(
          `Saved ${row.name} (${fmtInt(row.chars)} characters of text).`,
        )
      })
      .catch((e: unknown) => toast.error(`Not saved: ${errorSentence(e)}`))
      .finally(() => setSaving(false))
  }

  const addText = () => {
    const n = name.trim()
    if (!n || text.trim() === '') return
    save(createResumeText(n, text.trim()))
  }

  // A PDF for an existing name replaces its text and keeps the file (the
  // extension attaches it where a form takes one); pendingName carries the
  // row's name when the upload was asked from the row itself.
  const [pendingName, setPendingName] = useState<string | null>(null)
  const addPdf = (file: File) => {
    const n = pendingName ?? (name.trim() || file.name.replace(/\.pdf$/i, ''))
    setPendingName(null)
    save(uploadResumePdf(n, file))
  }

  const rename = (r: Resume, next: string) => {
    const n = next.trim()
    if (!n || n === r.name) return
    renameResume(r.id, n)
      .then((row) =>
        setResumes((prev) =>
          prev ? prev.map((x) => (x.id === r.id ? row : x)) : prev,
        ),
      )
      .catch((e: unknown) => toast.error(`Not renamed: ${errorSentence(e)}`))
  }
  const retext = async (
    r: Resume,
    next: string,
    baseUpdatedAt: string,
  ): Promise<string> => {
    try {
      const row = await saveResumeText(r.id, next.trim(), baseUpdatedAt)
      setResumes((prev) =>
        prev ? prev.map((x) => (x.id === r.id ? row : x)) : prev,
      )
      return row.updated_at
    } catch (e: unknown) {
      toast.error(`Not saved: ${errorSentence(e)}`)
      throw e
    }
  }
  const remove = (r: Resume) => {
    deleteResume(r.id)
      .then(() => {
        setResumes((prev) => (prev ? prev.filter((x) => x.id !== r.id) : prev))
        toast.success(`Removed ${r.name}.`)
      })
      .catch((e: unknown) => toast.error(`Not removed: ${errorSentence(e)}`))
  }

  const saveAutoDraft = (on: boolean) => {
    setAutoDraftSaving(true)
    setAutoDraft(on)
    getSettings()
      .then((s) => {
        const fresh = (s.prefs ?? {}) as Record<string, unknown>
        return putSettings({ prefs: { ...fresh, auto_draft: on } })
      })
      .then(() =>
        toast.success(
          on
            ? 'Answers will be drafted ahead of time for postings on your board.'
            : 'Answers are drafted only when you ask.',
        ),
      )
      .catch((e: unknown) => {
        setAutoDraft(!on)
        toast.error(`Not saved: ${errorSentence(e)}`)
      })
      .finally(() => setAutoDraftSaving(false))
  }

  const saveStyle = (value: string) => {
    setStyleSaving(true)
    putSettings({ writing_style: value })
      .then(() => {
        setStyle(value === '' ? null : value)
        toast.success(
          value === '' ? 'Back to the built-in style.' : 'Writing style saved.',
        )
      })
      .catch((e: unknown) => toast.error(`Not saved: ${errorSentence(e)}`))
      .finally(() => setStyleSaving(false))
  }

  return (
    <div>
      <PageHeader
        title="Applications"
        description="What your application answers are written from: the resume you keep here, write-ups of your work, and the way you want them to read. Drafts appear on each job's panel and are never submitted for you."
      />

      {state === 'missing' && (
        <LoadState state="missing" noun="application answers" />
      )}
      {state === 'error' && <LoadState state="error" noun="your resumes" />}

      {/* Shaped like the resumes panel below, so its 384px text box does
          not arrive into an empty page. */}
      {state === 'loading' && (
        <Panel className="mb-4">
          <Skeleton className="h-5 w-24" />
          <Skeleton className="mt-2 h-3.5 w-64" />
          <Skeleton className="mt-4 h-8 w-full" />
          <Skeleton className="mt-2 h-96 w-full" />
          <Skeleton className="mt-1 ml-auto h-4 w-24" />
          <Skeleton className="mt-2 h-7 w-44" />
        </Panel>
      )}

      {state === 'ok' && (
        <>
          <Panel className="mb-4">
            <PanelHead
              title="Resumes"
              description={
                <>
                  Paste the text, or upload a PDF.{' '}
                  <Hint text="The PDF is read into text, and the file is kept so the assisted-apply extension can attach it where a form takes one. Saving under an existing name replaces that resume. The most recently updated one is used unless a job picks another.">
                    details
                  </Hint>
                </>
              }
            />

            {resumes && resumes.length > 0 && (
              <ul className="mt-3 divide-y divide-[var(--x-hair)]">
                {resumes.map((r) => (
                  <ResumeRow
                    key={String(r.id)}
                    r={r}
                    open={open === r.id}
                    onOpen={() => setOpen(open === r.id ? null : r.id)}
                    onRename={(n) => rename(r, n)}
                    onRetext={(t, baseUpdatedAt) => retext(r, t, baseUpdatedAt)}
                    onRemove={() => remove(r)}
                    onAttach={() => {
                      setPendingName(r.name)
                      fileRef.current?.click()
                    }}
                  />
                ))}
              </ul>
            )}

            <div className="mt-4 grid gap-2 sm:grid-cols-[14rem_1fr]">
              <Input
                aria-label="Resume name"
                placeholder="name, e.g. General 2026"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <div className="flex flex-wrap items-center gap-2">
                <input
                  ref={fileRef}
                  type="file"
                  accept="application/pdf"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) addPdf(f)
                    e.target.value = ''
                  }}
                />
                <Btn
                  size="sm"
                  variant="outline"
                  disabled={saving}
                  onClick={() => {
                    // A row's own upload that was cancelled in the file
                    // dialog leaves its name pending.
                    setPendingName(null)
                    fileRef.current?.click()
                  }}
                >
                  <Upload className="h-3.5 w-3.5" strokeWidth={1.5} /> Upload a
                  PDF
                </Btn>
                <span className="text-[11px] text-[var(--x-ash)]">
                  uses the name above, or the file name
                </span>
              </div>
            </div>
            <TextArea
              aria-label="Resume text"
              className="mt-2 h-96 w-full font-mono text-xs"
              placeholder="or paste the resume text here"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <SubLine className="mt-1 text-right tabular-nums">
              {fmtInt(text.length)} characters
            </SubLine>
            <div className="mt-2">
              <Btn
                size="sm"
                variant="primary"
                disabled={saving || name.trim() === '' || text.trim() === ''}
                onClick={addText}
              >
                <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> Save the
                pasted text
              </Btn>
            </div>
          </Panel>

          <BackgroundPanel />

          {style !== undefined && autoDraft !== null && (
            <Panel className="mb-4">
              <SwitchRow
                checked={autoDraft}
                disabled={autoDraftSaving}
                onChange={saveAutoDraft}
                label="Draft answers ahead of time for postings on my board"
                description="Once an hour, the forms of the postings on your board are read and every missing answer is drafted in one batch at half price, so the answer is ready when you open the posting. Off means answers are drafted only when you ask on a posting."
              />
            </Panel>
          )}

          {style !== undefined && (
            <Panel className="mb-4">
              <PanelHead
                title="Writing style"
                description="How the drafts should read, in your words. Leave it empty to use the built-in style shown greyed below."
              />
              <TextArea
                aria-label="Writing style"
                className="mt-3 h-32 w-full"
                maxLength={6000}
                placeholder={defaultStyle ?? 'the built-in style'}
                value={styleDraft}
                onChange={(e) => setStyleDraft(e.target.value)}
              />
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Btn
                  size="sm"
                  variant="primary"
                  disabled={styleSaving || styleDraft === (style ?? '')}
                  onClick={() => saveStyle(styleDraft.trim())}
                >
                  Save style
                </Btn>
                {style && (
                  <Btn
                    size="sm"
                    variant="ghost"
                    disabled={styleSaving}
                    onClick={() => {
                      setStyleDraft('')
                      saveStyle('')
                    }}
                  >
                    Clear, use the built-in style
                  </Btn>
                )}
                <span className="ml-auto text-[11px] text-[var(--x-ash)] tabular-nums">
                  {fmtInt(styleDraft.length)} / 6,000
                </span>
              </div>
            </Panel>
          )}
        </>
      )}
    </div>
  )
}

function ResumeRow({
  r,
  open,
  onOpen,
  onRename,
  onRetext,
  onRemove,
  onAttach,
}: {
  r: Resume
  open: boolean
  onOpen: () => void
  onRename: (name: string) => void
  onRetext: (text: string, baseUpdatedAt: string) => Promise<string>
  onRemove: () => void
  onAttach: () => void
}) {
  const [nameDraft, setNameDraft] = useState(r.name)
  const [textDraft, setTextDraft] = useState('')
  const [loadedText, setLoadedText] = useState<string | null>(null)
  const [loadedAt, setLoadedAt] = useState<string | null>(null)
  const [textError, setTextError] = useState<string | null>(null)
  const [savingText, setSavingText] = useState(false)
  useEffect(() => setNameDraft(r.name), [r.name])
  useEffect(() => {
    if (!open) return
    let active = true
    setLoadedText(null)
    setTextError(null)
    loadResumeText(r.id)
      .then(({ text, updated_at }) => {
        if (!active) return
        setTextDraft(text)
        setLoadedText(text)
        setLoadedAt(updated_at)
      })
      .catch((error: unknown) => {
        if (active) setTextError(errorSentence(error))
      })
    return () => {
      active = false
    }
  }, [open, r.id])
  return (
    <li className="py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <FileText
          className="h-3.5 w-3.5 shrink-0 text-[var(--x-ash)]"
          strokeWidth={1.5}
        />
        <Input
          aria-label={`Name of ${r.name}`}
          className="h-7 w-56 text-xs"
          value={nameDraft}
          onChange={(e) => setNameDraft(e.target.value)}
          onBlur={() => onRename(nameDraft)}
        />
        {r.filename && <Tag tone="quiet">{r.filename}</Tag>}
        {r.has_pdf === true && (
          <a
            href={`${BASE_PATH}/api/v1/user/resumes/${encodeURIComponent(String(r.id))}/pdf`}
            target="_blank"
            rel="noopener noreferrer"
            className="text-[11px] text-[var(--x-slate)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
          >
            PDF
          </a>
        )}
        {r.has_pdf === false && (
          <button
            type="button"
            className="text-[11px] text-[var(--x-warn)] underline decoration-dotted underline-offset-[3px]"
            title="A pasted resume has no file to attach where a form takes one; upload the PDF under this name to keep both."
            onClick={onAttach}
          >
            no file to attach · upload the PDF
          </button>
        )}
        <span className="text-[11px] text-[var(--x-slate)] tabular-nums">
          {fmtInt(r.chars)} chars · updated {fmtDateTime(r.updated_at)}
        </span>
        <span className="ml-auto flex items-center gap-2">
          <button
            type="button"
            className="text-[11px] text-[var(--x-slate)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
            onClick={onOpen}
          >
            {open ? 'hide text' : 'edit text'}
          </button>
          <ConfirmBtn
            size="sm"
            variant="ghost"
            aria-label={`Remove resume ${r.name}`}
            confirm={`Remove ${r.name}?`}
            onConfirm={onRemove}
          >
            <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
          </ConfirmBtn>
        </span>
      </div>
      {open && (
        <>
          {textError && <SubLine className="mt-2">{textError}</SubLine>}
          {loadedText === null && !textError && (
            <SubLine className="mt-2">Loading text…</SubLine>
          )}
          {loadedText !== null && (
            <>
              <TextArea
                aria-label={`Text of ${r.name}`}
                className="mt-2 h-96 w-full font-mono text-xs"
                value={textDraft}
                onChange={(e) => setTextDraft(e.target.value)}
                disabled={savingText}
                onBlur={() => {
                  if (
                    loadedAt &&
                    textDraft.trim() !== loadedText.trim() &&
                    textDraft.trim() &&
                    !savingText
                  ) {
                    setSavingText(true)
                    onRetext(textDraft, loadedAt)
                      .then((updatedAt) => {
                        setLoadedText(textDraft)
                        setLoadedAt(updatedAt)
                      })
                      .catch(() => {})
                      .finally(() => setSavingText(false))
                  }
                }}
              />
              <SubLine className="mt-1 text-right tabular-nums">
                {fmtInt(textDraft.length)} characters
              </SubLine>
            </>
          )}
        </>
      )}
    </li>
  )
}
