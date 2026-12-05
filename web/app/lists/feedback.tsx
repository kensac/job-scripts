'use client'

import { useId, useState } from 'react'
import {
  Btn,
  Input,
  LabeledField,
  Menu,
  Modal,
  Notice,
  TextArea,
} from '@/app/admin/ui/kit'
import type { PublicReportKind } from '@/lib/jobs/lists/types'
import { BASE_PATH } from '@/lib/base-path'

/** The API's own bound on a message, so the counter and the refusal agree. */
const MESSAGE_MAX = 4000

/** What the form is about: the list as a whole, or one posting on it. */
export type FeedbackTarget =
  | { kind: 'list'; slug: string; name: string }
  | {
      kind: 'job'
      slug: string
      jobId: number
      label: string
      reportKinds: PublicReportKind[]
    }

/**
 * The sentence a failed send shows. The form keeps what the person wrote
 * whatever this says, so every branch reads as "not sent yet", never as
 * "your words are gone".
 *
 * The two intake refusals are the service's state, not a fault in the
 * message, and say so. A 422 names the field the API objected to. A
 * `detail` that is a bare string is a route the API does not have yet,
 * which is a deployment fact rather than the visitor's problem.
 */
export function feedbackFailure(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const { code, message } = detail as { code?: string; message?: string }
    if (code === 'FEEDBACK_BUSY')
      return 'A lot of feedback arrived in the last hour, so this was not sent. Please try again later.'
    if (code === 'FEEDBACK_CLOSED')
      return 'Feedback is switched off right now, so this was not sent.'
    if (message) return message
  }
  if (Array.isArray(detail)) {
    const fields = detail.flatMap((d) => {
      const loc = (d as { loc?: unknown[] }).loc ?? []
      return loc.slice(-1).map(String)
    })
    if (fields.includes('contact'))
      return 'That email address does not look right. Fix it, or leave it empty.'
    if (fields.includes('kind'))
      return 'That kind of problem is not one this list takes any more. Reload the page and pick again.'
    if (fields.includes('message'))
      return `Write something first, up to ${MESSAGE_MAX.toLocaleString()} characters.`
  }
  if (status === 404 && typeof detail === 'string')
    return 'Feedback is not available on this list yet.'
  return status >= 500
    ? 'The list could not be reached, so this was not sent. Try again in a moment.'
    : `This was not sent (${status}).`
}

/**
 * One form for both questions a visitor can answer: "what would make this
 * list more useful to you" and "what is wrong with this posting". It goes
 * to the person who keeps the lists, anonymously unless they leave an
 * address, and says so before they write anything.
 */
export function FeedbackModal({
  target,
  onClose,
}: {
  target: FeedbackTarget | null
  onClose: () => void
}) {
  return (
    <Modal
      open={target !== null}
      onClose={onClose}
      className="max-w-lg"
      title={
        target?.kind === 'job'
          ? 'Report a problem'
          : 'How can this list help you?'
      }
    >
      {/* Keyed by target, so a form opened for another posting starts
          empty rather than carrying the last one's words. */}
      {target && (
        <FeedbackForm
          key={target.kind === 'job' ? `job-${target.jobId}` : 'list'}
          target={target}
          onClose={onClose}
        />
      )}
    </Modal>
  )
}

function FeedbackForm({
  target,
  onClose,
}: {
  target: FeedbackTarget
  onClose: () => void
}) {
  const ids = useId()
  const [message, setMessage] = useState('')
  const [contact, setContact] = useState('')
  const [reportKind, setReportKind] = useState<string | null>(
    target.kind === 'job' ? (target.reportKinds[0]?.kind ?? null) : null,
  )
  const [state, setState] = useState<
    | { s: 'editing' }
    | { s: 'sending' }
    | { s: 'sent' }
    | { s: 'failed'; why: string }
  >({ s: 'editing' })

  // The server says which kinds need words; the form does not keep a copy.
  const needsMessage =
    target.kind === 'list' ||
    (target.reportKinds.find((k) => k.kind === reportKind)?.message_required ??
      true)
  const canSend =
    state.s !== 'sending' &&
    message.length <= MESSAGE_MAX &&
    (!needsMessage || message.trim().length > 0) &&
    (target.kind === 'list' || reportKind !== null)

  const send = async () => {
    setState({ s: 'sending' })
    const url =
      target.kind === 'list'
        ? `${BASE_PATH}/api/v1/public/job-lists/${encodeURIComponent(target.slug)}/feedback`
        : `${BASE_PATH}/api/v1/public/job-lists/${encodeURIComponent(target.slug)}/jobs/${target.jobId}/report`
    const body =
      target.kind === 'list'
        ? { message, contact: contact.trim() || null }
        : { kind: reportKind, message, contact: contact.trim() || null }
    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      })
      if (res.ok) {
        setState({ s: 'sent' })
        return
      }
      const parsed = await res.json().catch(() => null)
      setState({ s: 'failed', why: feedbackFailure(res.status, parsed) })
    } catch {
      setState({
        s: 'failed',
        why: 'The list could not be reached, so this was not sent. Try again in a moment.',
      })
    }
  }

  if (state.s === 'sent') {
    return (
      <div className="space-y-4">
        <Notice tone="good">
          Sent. Thank you
          {contact.trim()
            ? `; a reply, if one is needed, goes to ${contact.trim()}`
            : ''}
          .
        </Notice>
        <div className="flex justify-end">
          <Btn variant="primary" onClick={onClose}>
            Done
          </Btn>
        </div>
      </div>
    )
  }

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        if (canSend) void send()
      }}
    >
      <p className="text-sm text-[var(--x-slate)]">
        {target.kind === 'list' ? (
          <>
            Roles, places or companies missing from {target.name}, something
            that is wrong, or what would make it more useful to you. This goes
            to the person who keeps these lists.
          </>
        ) : (
          <>
            About <span className="text-[var(--x-ink)]">{target.label}</span>.
            This goes to the person who keeps these lists, who can fix it for
            everyone.
          </>
        )}
      </p>

      {target.kind === 'job' && (
        <LabeledField label="What is wrong">
          <Menu
            required
            value={reportKind}
            onChange={setReportKind}
            label="What is wrong"
            options={target.reportKinds.map((k) => ({
              value: k.kind,
              label: k.label,
            }))}
          />
        </LabeledField>
      )}

      <LabeledField
        label={needsMessage ? 'Message' : 'Details (optional)'}
        htmlFor={`${ids}-message`}
        hint={
          message.length > MESSAGE_MAX
            ? `${(message.length - MESSAGE_MAX).toLocaleString()} characters over the limit`
            : undefined
        }
      >
        <TextArea
          id={`${ids}-message`}
          className="h-32 w-full"
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder={
            target.kind === 'list'
              ? 'More roles in Toronto, fewer senior roles, a filter for...'
              : 'What should it say instead?'
          }
        />
      </LabeledField>

      <LabeledField
        label="Your email (optional)"
        htmlFor={`${ids}-contact`}
        hint="Only if you would like a reply. It is not shown to anyone else."
      >
        <Input
          id={`${ids}-contact`}
          type="email"
          autoComplete="email"
          className="w-full"
          value={contact}
          onChange={(e) => setContact(e.target.value)}
          placeholder="you@example.com"
        />
      </LabeledField>

      {state.s === 'failed' && <Notice tone="danger">{state.why}</Notice>}

      <div className="flex justify-end gap-2">
        <Btn variant="ghost" onClick={onClose}>
          Cancel
        </Btn>
        <Btn variant="primary" type="submit" disabled={!canSend}>
          {state.s === 'sending' ? 'Sending…' : 'Send'}
        </Btn>
      </div>
    </form>
  )
}
