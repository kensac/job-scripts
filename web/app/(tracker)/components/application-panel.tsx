'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { Copy, RefreshCw, Sparkles, Trash2, Wand2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  EmptyText,
  Input,
  Menu,
  SectionLabel,
  Spin,
  SubLine,
  Tag,
  TextArea,
} from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import { useCentrifugoSubscription } from '@/hooks/useCentrifugo'
import {
  getUserChannelToken,
  type TaskEvent,
} from '@/lib/jobs/tracker/realtime'
import {
  addApplicationQuestion,
  deleteApplicationQuestion,
  draftApplication,
  getApplication,
  putApplicationAnswer,
  refineApplicationAnswer,
} from '@/lib/jobs/tracker/client'
import {
  INFLIGHT_STATUSES,
  isInflight,
  TrackerApiError,
  type ApplicationQuestion,
  type ApplicationView,
  type InflightTask,
} from '@/lib/jobs/tracker/types'
import { useTracker } from './shell'

/**
 * The free-response half of an application form, drafted here and never
 * submitted anywhere: the questions read off the form (Greenhouse, Ashby,
 * Lever, Workable) or pasted for a host the API cannot read, one editable
 * draft per question written from a resume kept on the account in the
 * person's own writing style, and a refine loop per draft whose turns
 * stay visible. Rendered by presence: a deploy without the endpoint
 * (404) shows nothing.
 *
 * The draft runs as a task, and the rule for every view that is the
 * product of one (the maintainer, job-scripts #402): "running" and the disabled
 * buttons come from the view's own `task` field, on first load included;
 * a second request is refused by the API (409 IN_PROGRESS) and shown as a
 * sentence; the view reloads on the task event matched by SUBJECT (kind
 * application_draft and this job's id), never by a remembered task id,
 * so a draft started in another tab or before a reload lands on its own.
 */

function errorSentence(e: unknown): string {
  if (e instanceof TrackerApiError) {
    // A 402 (no key, no model, budget spent) carries the API's own
    // actionable sentence; it wins over the fallbacks below, which cover
    // an older deploy that sends the code alone.
    const served = /^request failed/.test(e.message) ? null : e.message
    switch (e.code) {
      case 'NO_RESUME':
        return 'Add a resume first (Settings, Applications).'
      case 'NO_API_KEY':
        return (
          served ?? 'No AI key is set for your account (Settings, AI & keys).'
        )
      case 'NO_MODEL':
        return (
          served ??
          'No model is available for your account (Settings, AI & keys).'
        )
      case 'BUDGET_EXCEEDED':
        return served ?? 'Your AI budget for this period is used up.'
      case 'NO_ANSWER':
        return 'The model returned nothing this time; try again.'
      case 'IN_PROGRESS':
        return 'Already drafting; the answers land here when it finishes.'
      default:
        return e.message
    }
  }
  return 'something went wrong'
}

const TERMINAL = new Set(['done', 'failed', 'cancelled'])

export function ApplicationPanel({ jobId }: { jobId: number | string }) {
  const { userId } = useTracker()
  const [view, setView] = useState<ApplicationView | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [resumeId, setResumeId] = useState<string | null>(null)
  // Between the 202 and the reload that shows the server's task: the
  // buttons stay disabled so nothing queues twice in that gap.
  const [starting, setStarting] = useState(false)
  // The latest progress sentence from the event stream, for the line
  // under the button; the view's task carries one too on load.
  const [progressLabel, setProgressLabel] = useState<string | null>(null)
  const [newQuestion, setNewQuestion] = useState('')
  const [adding, setAdding] = useState(false)

  const load = useCallback(() => {
    let stale = false
    getApplication(jobId)
      .then((v) => {
        if (stale) return
        setView(v)
        setState('ok')
        setStarting(false)
      })
      .catch((e: unknown) => {
        if (stale) return
        setState(
          e instanceof TrackerApiError && (e.status === 404 || e.status === 405)
            ? 'missing'
            : 'error',
        )
      })
    return () => {
      stale = true
    }
  }, [jobId])
  useEffect(load, [load])

  const task: InflightTask | null = view?.task ?? null
  const inflight = starting || isInflight(task)

  // Subject-matched events: this job's draft task, whatever started it.
  const { data: taskEvent, gaps: liveGaps } =
    useCentrifugoSubscription<TaskEvent>(
      userId !== null ? `jobtracker:user.${userId}` : null,
      { getToken: getUserChannelToken },
    )
  // The channel came back without the gap replayed: the draft this panel
  // waits on may have finished meanwhile, so read the server's word again.
  useEffect(() => {
    if (liveGaps === 0) return
    load()
  }, [liveGaps, load])
  // Each event is handled once: the reload it triggers changes `task`,
  // which re-runs this effect against the same event, and a terminal
  // event would toast and reload twice.
  const handledEvent = useRef<TaskEvent | null>(null)
  useEffect(() => {
    if (!taskEvent || taskEvent === handledEvent.current) return
    handledEvent.current = taskEvent
    const t = taskEvent.task
    if (!t) return
    // The hourly sweep drafts every missing answer on the board with no
    // job_id of its own; at its end this job may have gained a draft.
    if (t.kind === 'application_sweep') {
      if (TERMINAL.has(t.status)) load()
      return
    }
    if (t.kind !== 'application_draft') return
    if (t.job_id === undefined || String(t.job_id) !== String(jobId)) return
    // The server's label carries the outcome counts as text (written,
    // superseded, unknown request); it is shown whole.
    const label = t.progress?.label
    if (label) setProgressLabel(label)
    if (TERMINAL.has(t.status)) {
      if (t.status === 'done') {
        toast.success(label ? `Drafts: ${label}.` : 'Drafts are ready.')
      } else {
        toast.error(`Drafting ${t.status}${t.error ? `: ${t.error}` : ''}.`)
      }
      setProgressLabel(null)
      load()
    } else if (!isInflight(task) && INFLIGHT_STATUSES.has(t.status)) {
      // Started elsewhere (another tab): pick up the server's state.
      load()
    }
  }, [taskEvent, jobId, load, task])

  // Fallback reads while a task is in flight, for a missed event only:
  // the event is the signal.
  const fallbackTimers = useRef<Array<ReturnType<typeof setTimeout>>>([])
  useEffect(() => {
    for (const h of fallbackTimers.current) clearTimeout(h)
    fallbackTimers.current = []
    if (!isInflight(task)) return
    fallbackTimers.current = [45000, 5 * 60000, 15 * 60000].map((ms) =>
      setTimeout(load, ms),
    )
    return () => {
      for (const h of fallbackTimers.current) clearTimeout(h)
      fallbackTimers.current = []
    }
  }, [task, load])

  const startDraft = (opts: { refresh?: boolean; keys?: string[] } = {}) => {
    if (inflight) return
    setStarting(true)
    const chosen = resumeId ?? undefined
    draftApplication(jobId, {
      ...(chosen ? { resume_id: chosen } : {}),
      ...opts,
    })
      .then(() => load())
      .catch((e: unknown) => {
        toast.error(
          e instanceof TrackerApiError && e.code === 'IN_PROGRESS'
            ? errorSentence(e)
            : `Not started: ${errorSentence(e)}`,
        )
        // A refusal means the server holds a task: show it.
        load()
      })
  }

  const replaceQuestion = (q: ApplicationQuestion) =>
    setView((prev) =>
      prev
        ? {
            ...prev,
            questions: prev.questions.map((x) => (x.key === q.key ? q : x)),
          }
        : prev,
    )

  const addQuestion = () => {
    const text = newQuestion.trim()
    if (text.length < 3) return
    setAdding(true)
    addApplicationQuestion(jobId, { question: text })
      .then((q) => {
        setView((prev) =>
          prev
            ? {
                ...prev,
                questions: prev.questions.some((x) => x.key === q.key)
                  ? prev.questions
                  : [...prev.questions, { ...q, turns: q.turns ?? [] }],
              }
            : prev,
        )
        setNewQuestion('')
      })
      .catch((e: unknown) => toast.error(`Not added: ${errorSentence(e)}`))
      .finally(() => setAdding(false))
  }

  if (state === 'missing') return null
  if (state === 'loading')
    return (
      <p className="mt-2 text-xs text-[var(--x-ash)]">
        Reading the application…
      </p>
    )
  if (state === 'error' || !view)
    return (
      <p className="mt-2 text-xs text-[var(--x-danger)]">
        Could not read this application.{' '}
        <button type="button" className="underline" onClick={load}>
          Retry
        </button>
      </p>
    )

  const { form } = view
  const unread = form.supported && form.fetched_at === null
  const resumes = view.resumes
  const hasResume = resumes.length > 0
  // By presence: a deploy without `multiline` treats everything as an
  // answer to draft, which is what it did before the field existed.
  const answers = view.questions.filter((q) => q.multiline !== false)
  const fields = view.questions.filter((q) => q.multiline === false)
  const drafted = answers.filter((q) => q.draft)
  // A draft whose newest model turn came from the hourly sweep was made
  // before anyone opened the posting; the line says so.
  const ahead = drafted.filter((q) => {
    const last = [...(q.turns ?? [])]
      .reverse()
      .find((t) => t.role === 'assistant')
    return last?.kind === 'sweep'
  }).length
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`
  const statusLine = !form.supported
    ? `${form.host ? `${form.host}'s` : "This host's"} form cannot be read here; paste the questions below.`
    : unread
      ? `${form.host ?? 'The form'} can be read; nothing has been read yet.`
      : form.error
        ? `Reading ${form.host ?? 'the form'} failed: ${form.error}`
        : `${form.host ?? 'Form'} read ${form.fetched_at ? fmtDateTime(form.fetched_at) : ''}: ${
            answers.length === 0 && fields.length > 0
              ? `${plural(fields.length, 'field')}, none needing a written answer.`
              : `${plural(answers.length, 'question')}${
                  fields.length > 0
                    ? ` and ${plural(fields.length, 'field')} to fill`
                    : ''
                }${
                  inflight || drafted.length === 0
                    ? ''
                    : `, ${drafted.length === answers.length ? 'all' : drafted.length} drafted${
                        ahead === drafted.length
                          ? ' ahead of time'
                          : ahead > 0
                            ? ` (${ahead} ahead of time)`
                            : ''
                      }`
                }.`
          }`
  const runningLabel =
    progressLabel ?? task?.progress?.label ?? (starting ? 'starting' : null)
  const offersDraft = unread || answers.length > 0 || !form.supported

  return (
    <div className="mt-2 space-y-3">
      <p className="text-xs text-[var(--x-slate)]">{statusLine}</p>

      <div className="flex flex-wrap items-center gap-2">
        {resumes.length > 1 && (
          <Menu
            label="Resume"
            placeholder={`${resumes[0]?.name ?? 'Most recent'} (latest)`}
            value={resumeId}
            options={resumes.map((r) => ({
              value: String(r.id),
              label: r.name,
            }))}
            onChange={setResumeId}
          />
        )}
        {hasResume ? (
          offersDraft && (
            <Btn
              size="sm"
              variant="primary"
              disabled={inflight}
              onClick={() => startDraft(unread ? { refresh: true } : {})}
              title="Writes one draft per question that needs a written answer, from your resume, in your writing style. Uses your own AI budget."
            >
              <Sparkles className="h-3.5 w-3.5" strokeWidth={1.5} />{' '}
              {inflight
                ? 'Drafting…'
                : unread
                  ? 'Read the form and draft'
                  : drafted.length > 0
                    ? 'Draft again'
                    : 'Draft answers'}
            </Btn>
          )
        ) : (
          <span className="text-xs text-[var(--x-slate)]">
            Add a resume under{' '}
            <Link
              href="/applications"
              className="underline decoration-dotted underline-offset-[3px]"
            >
              Applications
            </Link>{' '}
            to draft answers.
          </span>
        )}
        {form.supported && !unread && (
          <Btn
            size="sm"
            variant="ghost"
            disabled={inflight}
            onClick={() => startDraft({ refresh: true })}
            title="Re-reads the form for new or changed questions, then drafts."
          >
            <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.5} /> Re-read the
            form
          </Btn>
        )}
        {inflight && (
          <span className="text-[11px] text-[var(--x-slate)]">
            {runningLabel
              ? `Drafting (${runningLabel})`
              : 'Drafting; the answers land here when it finishes.'}
          </span>
        )}
      </div>

      {view.questions.length === 0 ? (
        <EmptyText>
          {form.supported
            ? 'No questions yet.'
            : 'No questions yet; paste one below.'}
        </EmptyText>
      ) : (
        <ul className="space-y-3">
          {view.questions.map((q) => (
            <QuestionCard
              key={q.key}
              jobId={jobId}
              q={q}
              resumeId={resumeId}
              busy={inflight}
              onChange={replaceQuestion}
              onDraftOne={() => startDraft({ keys: [q.key] })}
              onDelete={() =>
                deleteApplicationQuestion(jobId, q.key)
                  .then(() =>
                    setView((prev) =>
                      prev
                        ? {
                            ...prev,
                            questions: prev.questions.filter(
                              (x) => x.key !== q.key,
                            ),
                          }
                        : prev,
                    ),
                  )
                  .catch((e: unknown) => {
                    toast.error(`Not removed: ${errorSentence(e)}`)
                  })
              }
            />
          ))}
        </ul>
      )}

      <div className="flex items-start gap-2">
        <TextArea
          aria-label="Paste a question from the application form"
          className="h-16 flex-1"
          placeholder="Paste a question from the form (for hosts we cannot read, or one we missed)"
          value={newQuestion}
          onChange={(e) => setNewQuestion(e.target.value)}
        />
        <Btn
          size="sm"
          variant="outline"
          disabled={adding || newQuestion.trim().length < 3}
          onClick={addQuestion}
          title="A question is at least three characters."
        >
          Add question
        </Btn>
      </div>
    </div>
  )
}

function turnLabel(t: { role: string; kind?: string }): string {
  if (t.kind === 'draft') return 'draft'
  if (t.kind === 'sweep') return 'drafted ahead of time'
  if (t.kind === 'refine') return 'refined'
  if (t.kind === 'instruction') return 'you asked'
  if (t.kind === 'edit') return 'you edited'
  return t.role === 'user' ? 'you' : 'draft'
}

function QuestionCard({
  jobId,
  q,
  resumeId,
  busy,
  onChange,
  onDraftOne,
  onDelete,
}: {
  jobId: number | string
  q: ApplicationQuestion
  resumeId: string | null
  busy: boolean
  onChange: (q: ApplicationQuestion) => void
  onDraftOne: () => void
  onDelete: () => Promise<void>
}) {
  const [draft, setDraft] = useState(q.draft ?? '')
  // A background reload (the hourly sweep, or gap recovery) replaces the
  // whole view; it must not clobber someone mid-sentence here. The prop
  // only resyncs the box when nobody is typing in it AND there is no
  // unsaved (or still-saving) edit sitting in it.
  const [focused, setFocused] = useState(false)
  const [dirty, setDirty] = useState(false)
  useEffect(() => {
    if (focused || dirty) return
    setDraft(q.draft ?? '')
  }, [q.draft, focused, dirty])
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved'>(
    'idle',
  )
  useEffect(() => {
    if (saveState !== 'saved') return
    const t = setTimeout(() => setSaveState('idle'), 2000)
    return () => clearTimeout(t)
  }, [saveState])
  const [instruction, setInstruction] = useState('')
  const [refining, setRefining] = useState(false)
  const [turnsOpen, setTurnsOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const turns = q.turns ?? []
  // A one-line box (URL, salary, date) is a field to fill, not an
  // answer to draft: it gets an input and nothing else.
  const isField = q.multiline === false

  const editDraft = (value: string) => {
    setDraft(value)
    setDirty(true)
    setSaveState('idle')
  }

  const saveEdit = () => {
    if (draft.trim() === (q.draft ?? '').trim()) {
      setDirty(false)
      return
    }
    setSaveState('saving')
    putApplicationAnswer(jobId, q.key, draft.trim())
      .then((row) => {
        onChange({ ...row, turns: row.turns ?? q.turns })
        // Only now does the local edit match what the server (and the
        // prop) hold, so only now is it safe for a background resync to
        // touch this field again.
        setDirty(false)
        setSaveState('saved')
      })
      .catch((e: unknown) => {
        toast.error(`Not saved: ${errorSentence(e)}`)
        setSaveState('idle')
        // `dirty` stays true: the box still holds an edit the server
        // never got, and a background refresh must not erase it.
      })
  }
  const refine = () => {
    const text = instruction.trim()
    if (!text) return
    setRefining(true)
    refineApplicationAnswer(jobId, q.key, {
      instruction: text,
      ...(resumeId ? { resume_id: resumeId } : {}),
    })
      .then((row) => {
        onChange({ ...row, turns: row.turns ?? q.turns })
        setInstruction('')
        setTurnsOpen(true)
      })
      .catch((e: unknown) => {
        // The saved answer moved under this refinement (an edit here or
        // in another tab landed first): the server kept the newer edit,
        // so show it and say so rather than overwrite it.
        if (e instanceof TrackerApiError && e.code === 'ANSWER_CHANGED') {
          getApplication(jobId)
            .then((v) => {
              const fresh = v.questions.find((x) => x.key === q.key)
              if (fresh) onChange({ ...fresh, turns: fresh.turns ?? q.turns })
            })
            .catch(() => {})
          toast(
            'Your newer edit was kept; the refinement was not applied to it.',
          )
          return
        }
        toast.error(`Not refined: ${errorSentence(e)}`)
      })
      .finally(() => setRefining(false))
  }
  const copy = () => {
    navigator.clipboard
      .writeText(draft)
      .then(() => toast.success('Copied.'))
      .catch(() => toast.error('Could not copy; select the text instead.'))
  }

  if (isField) {
    return (
      <li className="rounded border border-[var(--x-hair)] p-3">
        <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
          <p className="min-w-0 flex-1 text-sm text-[var(--x-ink)]">
            {q.question}
          </p>
          {q.required && <Tag tone="quiet">required</Tag>}
          <Tag
            tone="quiet"
            title="A one-line box on the form; nothing to draft."
          >
            field
          </Tag>
        </div>
        <Input
          aria-label={`Your answer for: ${q.question}`}
          className="mt-2 h-8 w-full text-xs"
          placeholder="what you will put in this box, if you want it kept here"
          value={draft}
          onChange={(e) => editDraft(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => {
            setFocused(false)
            saveEdit()
          }}
        />
      </li>
    )
  }

  return (
    <li className="rounded border border-[var(--x-hair)] p-3">
      <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
        <p className="min-w-0 flex-1 text-sm text-[var(--x-ink)]">
          {q.question}
        </p>
        {q.required && <Tag tone="quiet">required</Tag>}
        {q.source === 'manual' && <Tag tone="neutral">pasted</Tag>}
        {q.source === 'manual' && (
          <ConfirmBtn
            size="sm"
            variant="ghost"
            aria-label="Remove this pasted question"
            title="Remove this pasted question"
            disabled={deleting}
            confirm="Remove this question?"
            onConfirm={() => {
              setDeleting(true)
              onDelete().finally(() => setDeleting(false))
            }}
          >
            <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
          </ConfirmBtn>
        )}
      </div>
      <TextArea
        id={`app-draft-${q.key}`}
        aria-label={`Draft for: ${q.question}`}
        className="mt-2 h-32 w-full"
        maxLength={20000}
        placeholder={
          q.draft === null
            ? 'No draft yet; draft it, or write your own answer here.'
            : ''
        }
        value={draft}
        onChange={(e) => editDraft(e.target.value)}
        onFocus={() => setFocused(true)}
        onBlur={() => {
          setFocused(false)
          saveEdit()
        }}
      />
      <div className="mt-1 flex items-center justify-between gap-2">
        <span className="flex items-center gap-1 text-[11px] text-[var(--x-ash)]">
          {saveState === 'saving' && (
            <>
              <Spin className="h-3 w-3" /> Saving…
            </>
          )}
          {saveState === 'saved' && 'Saved'}
        </span>
        <SubLine className="tabular-nums">{draft.length} / 20,000</SubLine>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Input
          aria-label={`Refine the draft for: ${q.question}`}
          className="h-7 min-w-[16rem] flex-1 text-xs"
          placeholder="Refine: shorter, mention the platform team, less formal…"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') refine()
          }}
          disabled={refining || q.draft === null}
        />
        <Btn
          size="sm"
          variant="primary"
          disabled={refining || instruction.trim() === '' || q.draft === null}
          onClick={refine}
          title="Rewrites this draft to your instruction; a few seconds, on your AI budget."
        >
          <Wand2 className="h-3.5 w-3.5" strokeWidth={1.5} />{' '}
          {refining ? 'Refining…' : 'Refine'}
        </Btn>
        {q.draft === null && (
          <Btn size="sm" variant="outline" disabled={busy} onClick={onDraftOne}>
            <Sparkles className="h-3.5 w-3.5" strokeWidth={1.5} /> Draft this
            one
          </Btn>
        )}
        <Btn size="sm" variant="ghost" disabled={!draft} onClick={copy}>
          <Copy className="h-3.5 w-3.5" strokeWidth={1.5} /> Copy
        </Btn>
        {turns.length > 0 && (
          <button
            type="button"
            className="ml-auto text-[11px] text-[var(--x-slate)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
            onClick={() => setTurnsOpen((o) => !o)}
          >
            {turnsOpen ? 'hide' : 'show'} {turns.length} turn
            {turns.length === 1 ? '' : 's'}
            {q.model ? ` · ${q.model}` : ''}
          </button>
        )}
      </div>
      {turnsOpen && turns.length > 0 && (
        <ol className="mt-2 space-y-1.5 border-l border-[var(--x-hair)] pl-3">
          {turns.map((t, i) => (
            <li key={i} className="text-xs">
              <SectionLabel>
                {turnLabel(t)}
                {t.at ? ` · ${fmtDateTime(t.at)}` : ''}
              </SectionLabel>
              <p className="whitespace-pre-wrap text-[var(--x-slate)]">
                {t.text}
              </p>
            </li>
          ))}
        </ol>
      )}
    </li>
  )
}
