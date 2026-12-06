'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  LoadState,
  Btn,
  Input,
  Modal,
  PanelHead,
  Signal,
  Skeleton,
  SubLine,
  Tag,
} from '@/app/admin/ui/kit'
import { fmtDate, fmtInt, humanize } from '@/app/admin/lib/format'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import {
  assignMessage,
  getFullMessage,
  getMessageCandidates,
  resolveItem,
} from '@/lib/jobs/tracker/client'
import { ResolveChoiceRow } from './resolve-choices'
import type { ResolveChoice } from '@/lib/jobs/tracker/types'
import type { FullMessage } from '@/lib/jobs/tracker/types'
import type {
  AssignTarget,
  CandidateBoardJob,
  MessageCandidate,
  MessageCandidates,
} from '@/lib/jobs/tracker/types'

const SAME_COMPANY = 'same company as this mail'

// Fallback only: the candidates endpoint serves the server's own
// `choices` array (resolve contract #271, shipped), and the modal renders
// the ones that attach the message to nothing from it. These two are what
// it offers before that answer, or on an API that predates it.
const REFUSAL_CHOICES: ResolveChoice[] = [
  {
    choice: 'not_an_application',
    label: 'Belongs to no application',
    eligible: true,
  },
  { choice: 'not_job_related', label: 'Not job mail', eligible: true },
]

type Choice =
  | { kind: 'application'; id: number }
  | { kind: 'job'; id: number }
  | { kind: 'new' }
  | null

function Row({
  selected,
  onSelect,
  primary,
  secondary,
}: {
  selected: boolean
  onSelect: () => void
  primary: React.ReactNode
  secondary: React.ReactNode
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        className={`w-full rounded border px-3 py-2 text-left transition-colors ${
          selected
            ? 'border-[var(--x-ash)] bg-[var(--x-wash)]'
            : 'border-[var(--x-hair)] hover:bg-[var(--x-wash)]'
        }`}
      >
        <span className="block text-sm text-[var(--x-ink)]">{primary}</span>
        <SubLine>{secondary}</SubLine>
      </button>
    </li>
  )
}

/**
 * Where a message belongs.
 *
 * The list you see before typing is NOT a search ranking: the matcher
 * refuses when two applications at one employer are both plausible, which
 * is why the message is unmatched at all, so the candidates it declined to
 * choose between come first. Two or more of them means it refused on
 * purpose, which is a different state from having found nothing and is
 * labelled as such. Search results are a separate list below, never
 * interleaved, because "same company as this mail" and "matched your
 * search" are different claims and merging them would launder one into the
 * other.
 *
 * There is deliberately no way to create a posting. An email cannot invent
 * a tracked job, so the third option creates an application with no posting
 * behind it and says that is what it does.
 */
export function MessageAssignModal({
  messageId,
  open,
  onClose,
  onAssigned,
}: {
  messageId: number
  open: boolean
  onClose: () => void
  onAssigned: (applicationId: number | null) => void
}) {
  const [data, setData] = useState<MessageCandidates | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  const [search, setSearch] = useState('')
  const debounced = useDebouncedValue(search, 300)
  const [choice, setChoice] = useState<Choice>(null)
  const [company, setCompany] = useState('')
  const [title, setTitle] = useState('')
  const [saving, setSaving] = useState(false)
  // The message itself. The modal asks "where does this belong?" and the
  // ONLY basis for answering is the mail; hiding it forced the reader to
  // remember the email or close the picker to reread it (the
  // maintainer's finding, and the excerpt lesson again one level up).
  const [fullMsg, setFullMsg] = useState<FullMessage | null>(null)

  useEffect(() => {
    if (!open) return
    setFullMsg(null)
    getFullMessage(messageId)
      .then(setFullMsg)
      .catch(() => {})
  }, [messageId, open])

  useEffect(() => {
    if (!open) return
    // Two keystrokes can race two requests; only the latest may land, or
    // a slow early response overwrites the results of the later search.
    let stale = false
    setState('loading')
    getMessageCandidates(messageId, debounced || undefined)
      .then((d) => {
        if (stale) return
        setData(d)
        setState('ok')
      })
      .catch(() => {
        if (!stale) setState('error')
      })
    return () => {
      stale = true
    }
  }, [messageId, debounced, open])

  const submit = useCallback(async () => {
    let target: AssignTarget | null = null
    if (choice?.kind === 'application') target = { application_id: choice.id }
    else if (choice?.kind === 'job') target = { job_id: choice.id }
    else if (choice?.kind === 'new' && company.trim())
      target = { company_name: company.trim(), title: title.trim() }
    if (!target) return
    setSaving(true)
    try {
      const r = await assignMessage(messageId, target)
      // whole_thread defaults true, so this can have moved a conversation
      // rather than a message. Say what happened rather than letting a
      // panel that looks like a single-row edit quietly move twelve.
      if (r.messages_assigned !== null && r.messages_assigned > 1) {
        toast.success(
          `Moved ${r.messages_assigned} messages in this conversation`,
        )
      }
      onAssigned(r.application_id)
      onClose()
    } catch (e) {
      toast.error(
        e instanceof Error ? e.message : 'could not assign this message',
      )
    } finally {
      setSaving(false)
    }
  }, [choice, company, title, messageId, onAssigned, onClose])

  const refuse = useCallback(
    async (choice: string) => {
      setSaving(true)
      try {
        await resolveItem(`message:${messageId}`, { choice })
        // No application to jump to: the message leaves the queue by
        // being answered, not by being attached.
        onAssigned(null)
        onClose()
      } catch (e) {
        toast.error(
          e instanceof Error ? e.message : 'could not record that decision',
        )
      } finally {
        setSaving(false)
      }
    },
    [messageId, onAssigned, onClose],
  )

  const refused = (data?.applications ?? []).filter(
    (a) => a.reason === SAME_COMPANY,
  )
  const found = (data?.applications ?? []).filter(
    (a) => a.reason !== SAME_COMPANY,
  )
  const canSubmit =
    choice !== null && (choice.kind !== 'new' || company.trim().length > 0)

  const appRow = (a: MessageCandidate) => (
    <Row
      key={a.id}
      selected={choice?.kind === 'application' && choice.id === a.id}
      onSelect={() => setChoice({ kind: 'application', id: a.id })}
      primary={
        <span className="flex flex-wrap items-center gap-2">
          {a.company_name || 'Unknown company'}
          {a.stage && <Tag tone="neutral">{humanize(a.stage)}</Tag>}
        </span>
      }
      secondary={
        <>
          {a.title || 'no title recorded'}
          {a.applied_at && <> · applied {fmtDate(a.applied_at)}</>}
          {a.event_count > 0 && <> · {fmtInt(a.event_count)} events</>}
        </>
      }
    />
  )

  return (
    <Modal
      open={open}
      onClose={onClose}
      className="max-w-3xl"
      title={
        <div className="min-w-0">
          <div className="truncate text-sm text-[var(--x-ink)]">
            Where does this message belong?
          </div>
          {data?.message && (
            <div className="truncate text-[11px] text-[var(--x-ash)]">
              {data.message.subject || 'no subject'} · {data.message.from_email}
            </div>
          )}
        </div>
      }
      footer={
        <div className="flex flex-wrap items-center gap-3">
          <Btn
            variant="primary"
            disabled={!canSubmit || saving}
            onClick={submit}
          >
            {saving ? 'Assigning…' : 'Assign this message'}
          </Btn>
          {/* Stated BEFORE the action, not reported after it: a person
              choosing where a message belongs is entitled to know the
              choice moves its whole conversation. */}
          <span className="text-[11px] text-[var(--x-ash)]">
            Moves every message in this conversation, not just this one.
          </span>
        </div>
      }
    >
      {/* The skeleton and the error surface replace the panel only before
          the FIRST load. A search re-fetch must not unmount the search box
          the person is typing into, so once data exists the panel stays
          mounted and later states report inline beside the input. */}
      {data === null && state === 'loading' && (
        <Skeleton className="h-64 w-full rounded" />
      )}
      {data === null && state === 'error' && (
        <LoadState state="error" noun="the candidates for this message" />
      )}

      {data && (
        <div className="space-y-4">
          {/* Quoted data, not interface copy: the mail renders as itself
              in a bounded region, whole (no excerpt), scrolling inside
              its own frame. The decision surface sits directly under the
              evidence it needs. */}
          {fullMsg?.body_text && (
            <div className="rounded border border-[var(--x-hair)] bg-[var(--x-wash)]">
              <div className="border-b border-[var(--x-hair)] px-3 py-1.5 text-[11px] text-[var(--x-ash)]">
                {fullMsg.from_name || fullMsg.from_email}
                {fullMsg.sent_at && <> · {fmtDate(fullMsg.sent_at)}</>}
              </div>
              <div className="max-h-56 overflow-y-auto px-3 py-2 text-sm leading-relaxed whitespace-pre-wrap text-[var(--x-ink)]">
                {fullMsg.body_text}
              </div>
            </div>
          )}
          {/* What the classifier read the message as, beside what is being
              chosen. It is the model's reading, not a fact about the job. */}
          {data.message &&
            (data.message.extracted_company ||
              data.message.extracted_title) && (
              <Signal hedged>
                The classifier read this as{' '}
                {data.message.extracted_company || 'an unnamed company'}
                {data.message.extracted_title
                  ? `, ${data.message.extracted_title}`
                  : ''}
                .
              </Signal>
            )}

          {/* The refusal, stated as a refusal. Two or more plausible
              applications at one employer is why this is unmatched: the
              matcher declined to guess rather than finding nothing. */}
          {refused.length > 0 && (
            <section>
              <PanelHead
                title={
                  data.same_company_candidates >= 2
                    ? 'The matcher would not choose between these'
                    : 'At the same company as this mail'
                }
                description={
                  data.same_company_candidates >= 2
                    ? `It found ${fmtInt(data.same_company_candidates)} applications at this employer and declined to guess which, which is why the message is unmatched rather than matched wrongly.`
                    : undefined
                }
              />
              <ul className="mt-2 space-y-2">{refused.map(appRow)}</ul>
            </section>
          )}

          <section>
            <PanelHead title="Search your applications" className="mb-2" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Company or title…"
              aria-label="Search your applications"
              className="w-full"
            />
            {state === 'error' && (
              <p className="mt-2 text-[11px] text-[var(--x-danger)]">
                Could not run that search; the lists below are from before it.
              </p>
            )}
            {state === 'ok' && debounced && found.length === 0 && (
              <p className="mt-2 text-[11px] text-[var(--x-ash)]">
                Nothing matched that search.
              </p>
            )}
            {found.length > 0 && (
              <ul className="mt-2 space-y-2">{found.map(appRow)}</ul>
            )}
          </section>

          {data.board_jobs.length > 0 && (
            <section>
              <PanelHead
                title="Postings you tracked but never recorded applying to"
                description="Choosing one records the application against that posting."
              />
              <ul className="mt-2 space-y-2">
                {data.board_jobs.map((j: CandidateBoardJob) => (
                  <Row
                    key={j.id}
                    selected={choice?.kind === 'job' && choice.id === j.id}
                    onSelect={() => setChoice({ kind: 'job', id: j.id })}
                    primary={j.company || 'Unknown company'}
                    secondary={
                      <>
                        {j.title || 'no title recorded'}
                        {j.status && <> · {humanize(j.status)}</>}
                      </>
                    }
                  />
                ))}
              </ul>
            </section>
          )}

          <section>
            <PanelHead
              title="None of these: record a new application"
              description="For mail that predates the catalog, where the posting was never tracked and never will be. This creates an application with no posting behind it; it does not create a posting."
            />
            <div className="mt-2 flex flex-wrap gap-2">
              <Input
                value={company}
                onChange={(e) => {
                  setCompany(e.target.value)
                  setChoice({ kind: 'new' })
                }}
                placeholder="Company"
                aria-label="Company for the new application"
                className="w-56"
              />
              <Input
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value)
                  setChoice({ kind: 'new' })
                }}
                placeholder="Title (optional)"
                aria-label="Title for the new application"
                className="w-56"
              />
            </div>
          </section>

          <section>
            <PanelHead
              title="Or say what this mail actually is"
              description="Both answers close the question without attaching the message to anything: the first agrees it belongs to no application (a recruiter approach, by design), the second says it is not job mail at all."
            />
            <div className="mt-2">
              <ResolveChoiceRow
                // The served verbs that need no target are the refusals;
                // the one that does (assign) is this modal's own picker.
                choices={
                  data?.choices
                    ? data.choices.filter((c) => !c.needs_target)
                    : REFUSAL_CHOICES
                }
                busy={saving}
                onChoose={(c) => void refuse(c.choice)}
              />
            </div>
          </section>
        </div>
      )}
    </Modal>
  )
}
