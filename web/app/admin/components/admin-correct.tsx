'use client'

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  DrawerSection,
  Field,
  Input,
  LoadState,
  Menu,
  Modal,
  PanelHead,
  Signal,
  Skeleton,
  SubLine,
  Tag,
} from '../ui/kit'
import { fmtDate, fmtInt, humanize } from '../lib/format'
import { useDebouncedValue } from '../lib/use-debounced-value'
import type { AdminCandidates } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/** Applications only. MatchOverride carries application_id and outcome and
 *  has no job_id, so an admin cannot attach a message to a board posting;
 *  offering it would post a field the API discards and file a no-match. */
type Choice = { kind: 'application'; id: number } | null

/**
 * Correcting one message: where it belongs, or what it is.
 *
 * This replaced a raw application-id input, which required already knowing
 * the id of the thing you were correcting to. That made the correction
 * usable only by someone who had just queried the database, which on an
 * admin surface is nearly a definition of the wrong tool.
 *
 * The candidate list is not a search ranking. The matcher REFUSES when
 * several applications at one employer are equally plausible, and those
 * refusals are the ones a person is best placed to settle, so they lead
 * and say what they are. Search results are a separate list: "at the same
 * company" and "matched your search" are different claims.
 *
 * Candidates resolve against the MESSAGE OWNER's applications rather than
 * the viewer's, which is the reason this is not the tracker's picker with
 * different auth.
 */
export function AdminCorrect({
  messageId,
  open,
  onClose,
  onDone,
}: {
  messageId: number
  open: boolean
  onClose: () => void
  onDone: () => void
}) {
  const [data, setData] = useState<AdminCandidates | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  const [search, setSearch] = useState('')
  const debounced = useDebouncedValue(search, 300)
  const [choice, setChoice] = useState<Choice>(null)
  const [kind, setKind] = useState<string | null>(null)
  const [kinds, setKinds] = useState<string[]>([])
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    // Two keystrokes race two candidate fetches; only the newest lands.
    let cancelled = false
    setState('loading')
    const q = debounced ? `?q=${encodeURIComponent(debounced)}` : ''
    fetch(`${BASE_PATH}/admin/api/mail/${messageId}/candidates${q}`, {
      cache: 'no-store',
    })
      .then((r) => (r.ok ? (r.json() as Promise<AdminCandidates>) : null))
      .then((d) => {
        if (cancelled) return
        if (!d) return setState('error')
        setData(d)
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [messageId, debounced, open])

  // Served rather than hardcoded: a local copy of a vocabulary is what
  // went stale and silently lost two providers on the settings page.
  useEffect(() => {
    if (!open) return
    fetch(`${BASE_PATH}/admin/api/message-kinds`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setKinds(Array.isArray(d?.kinds) ? d.kinds : []))
      .catch(() => setKinds([]))
  }, [open])

  const run = useCallback(
    async (fn: () => Promise<Response>, what: string) => {
      setBusy(true)
      try {
        const res = await fn()
        if (!res.ok) throw new Error(String(res.status))
        const body = (await res.json().catch(() => null)) as {
          affected_application_ids?: number[]
        } | null
        const moved = body?.affected_application_ids?.length ?? 0
        // Always answer the click: with no stage change the modal used to
        // close in silence, which reads as a button that does nothing. A
        // reclassification moves a DERIVED stage, possibly on an
        // application nobody is looking at, so the count is reported
        // rather than left to be discovered.
        toast.success(
          moved > 0
            ? `${what}; ${fmtInt(moved)} application${moved === 1 ? '' : 's'} changed stage`
            : `${what}; no stage changed`,
        )
        onDone()
        onClose()
      } catch {
        toast.error(`could not ${what.toLowerCase()}`)
      } finally {
        setBusy(false)
      }
    },
    [onDone, onClose],
  )

  const assign = () =>
    run(
      () =>
        fetch(`${BASE_PATH}/admin/api/mail/${messageId}/match`, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({
            application_id: choice?.kind === 'application' ? choice.id : null,
          }),
        }),
      'Matched',
    )

  const refuse = (outcome: 'no_application_found' | 'not_an_application') =>
    run(
      () =>
        fetch(`${BASE_PATH}/admin/api/mail/${messageId}/match`, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ application_id: null, outcome }),
        }),
      outcome === 'not_an_application'
        ? 'Recorded as belonging to no application'
        : 'Recorded that no application was found',
    )

  const reclassify = () =>
    kind &&
    run(
      () =>
        fetch(`${BASE_PATH}/admin/api/mail/${messageId}/classify`, {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ kind }),
        }),
      `Reclassified as ${humanize(kind)}`,
    )

  const refused = (data?.applications ?? []).filter(
    (a) => a.reason === 'same company as this mail',
  )
  const found = (data?.applications ?? []).filter(
    (a) => a.reason !== 'same company as this mail',
  )

  const row = (a: AdminCandidates['applications'][number]) => (
    <li key={a.id}>
      <button
        type="button"
        onClick={() => setChoice({ kind: 'application', id: a.id })}
        className={`w-full rounded border px-3 py-2 text-left transition-colors ${
          choice?.kind === 'application' && choice.id === a.id
            ? 'border-[var(--x-ash)] bg-[var(--x-wash)]'
            : 'border-[var(--x-hair)] hover:bg-[var(--x-wash)]'
        }`}
      >
        <span className="flex flex-wrap items-baseline gap-2 text-sm text-[var(--x-ink)]">
          {a.company_name || 'Unknown company'}
          {a.stage && <Tag tone="neutral">{humanize(a.stage)}</Tag>}
        </span>
        <SubLine>
          {a.title || 'no title recorded'}
          {a.applied_at && <> · applied {fmtDate(a.applied_at)}</>}
          {a.event_count > 0 && <> · {fmtInt(a.event_count)} events</>}
        </SubLine>
      </button>
    </li>
  )

  return (
    <Modal
      open={open}
      onClose={onClose}
      className="max-w-3xl"
      title={
        <div className="min-w-0">
          <div className="truncate text-sm text-[var(--x-ink)]">
            Correct this message
          </div>
          {data?.message && (
            <div className="truncate text-[11px] text-[var(--x-ash)]">
              {data.message.subject || 'no subject'} · {data.message.from_email}
            </div>
          )}
        </div>
      }
      footer={
        <Btn
          variant="primary"
          disabled={busy || choice === null}
          onClick={assign}
        >
          {busy ? 'Saving…' : 'Match to this application'}
        </Btn>
      }
    >
      {state === 'loading' && <Skeleton className="h-64 w-full rounded" />}
      {state === 'error' && (
        <LoadState state="error" noun="candidates for this message" />
      )}

      {state === 'ok' && data && (
        <div className="space-y-4">
          {/* The title bar truncates the subject and sender; this is the
              untruncated copy, so both are reachable without a hover. */}
          {data.message && (
            <Field
              label="Message"
              value={
                <>
                  <div className="break-words">
                    {data.message.subject || 'no subject'}
                  </div>
                  <div className="break-all text-[var(--x-slate)]">
                    {data.message.from_email}
                  </div>
                </>
              }
            />
          )}
          {data.message?.extracted_company && (
            <Signal hedged>
              The classifier read this as {data.message.extracted_company}
              {data.message.extracted_title
                ? `, ${data.message.extracted_title}`
                : ''}
              .
            </Signal>
          )}

          {refused.length > 0 && (
            <section>
              <PanelHead
                title={
                  data.same_company_candidates >= 2
                    ? 'The matcher would not choose between these'
                    : 'At the same company as this mail'
                }
              />
              {data.same_company_candidates >= 2 && (
                <p className="mt-1 text-[11px] leading-relaxed text-[var(--x-ash)]">
                  It found {fmtInt(data.same_company_candidates)} applications
                  at this employer and declined to guess which, which is why
                  this message is unmatched rather than matched wrongly.
                </p>
              )}
              <ul className="mt-2 space-y-2">{refused.map(row)}</ul>
            </section>
          )}

          <section>
            <PanelHead
              title="Search this owner's applications"
              className="mb-2"
            />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Company or title…"
              aria-label="Search the message owner's applications"
              className="w-full"
            />
            {found.length > 0 && (
              <ul className="mt-2 space-y-2">{found.map(row)}</ul>
            )}
            {debounced && found.length === 0 && (
              <p className="mt-2 text-[11px] text-[var(--x-ash)]">
                Nothing matched that search.
              </p>
            )}
          </section>

          {/* Two refusals, not one. Agreeing that a recruiter approach
              belongs to no application is a correct answer; failing to
              find the application it does belong to is not. Filing them
              together is what put 1,374 right answers in the failure
              pile. */}
          <DrawerSection label="Or record that there is nothing to match">
            <div className="flex flex-wrap gap-2">
              <Btn disabled={busy} onClick={() => refuse('not_an_application')}>
                Belongs to no application
              </Btn>
              <Btn
                disabled={busy}
                onClick={() => refuse('no_application_found')}
              >
                Could not find the application
              </Btn>
            </div>
          </DrawerSection>

          <DrawerSection label="Or correct what this message is">
            <Signal>
              A stage is derived from the kinds of an application&apos;s
              messages, so changing this moves that application&apos;s stage.
              The change appends: the model&apos;s reading stays readable
              underneath.
            </Signal>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <Menu
                value={kind}
                onChange={setKind}
                placeholder="Reclassify as…"
                label="Kind"
                options={kinds.map((k) => ({ value: k, label: humanize(k) }))}
              />
              <ConfirmBtn
                confirm="Confirm reclassification"
                disabled={busy || !kind}
                onConfirm={reclassify}
              >
                Reclassify
              </ConfirmBtn>
              <Btn
                variant="ghost"
                disabled={busy}
                onClick={() =>
                  run(
                    () =>
                      fetch(
                        `${BASE_PATH}/admin/api/mail/${messageId}/classify`,
                        {
                          method: 'POST',
                          headers: { 'content-type': 'application/json' },
                          body: JSON.stringify({ revert: true }),
                        },
                      ),
                    'Reverted to the model reading',
                  )
                }
              >
                Revert to the model
              </Btn>
            </div>
          </DrawerSection>
        </div>
      )}
    </Modal>
  )
}
