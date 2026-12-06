import { useEffect, useState } from 'react'
import { Pencil, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  EmptyText,
  Hint,
  Input,
  Ledger,
  LedgerHead,
  LoadState,
  Notice,
  TableSkeleton,
  Tag,
  Td,
  Th,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import { deleteAnswer, listAnswers, putAnswer } from '@/lib/jobs/tracker/client'
import type { RememberedAnswer } from '@/lib/jobs/tracker/types'
import { isMissing } from './is-missing'

export function AnswersTab() {
  const [rows, setRows] = useState<RememberedAnswer[] | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [search, setSearch] = useState('')
  useEffect(() => {
    listAnswers()
      .then((r) => {
        setRows(r)
        setState('ok')
      })
      .catch((e: unknown) => setState(isMissing(e) ? 'missing' : 'error'))
  }, [])
  if (state === 'loading') return <TableSkeleton rows={6} />
  if (state === 'missing')
    return <LoadState state="missing" noun="the answer bank" />
  if (state === 'error' || !rows)
    return <LoadState state="error" noun="the answer bank" />

  const q = search.trim().toLowerCase()
  const shown =
    q === ''
      ? rows
      : rows.filter(
          (r) =>
            r.label.toLowerCase().includes(q) ||
            r.value.toLowerCase().includes(q),
        )
  return (
    <div className="space-y-3">
      <p className="text-xs text-[var(--x-slate)]">
        Answers the extension remembered from forms you submitted, by the field
        label.{' '}
        <Hint text="It fills the same label with the same answer next time; edit one here and the next fill uses the edit, forget one and it asks again.">
          How this works
        </Hint>
      </p>
      <Input
        aria-label="Search answers"
        className="h-8 w-full max-w-sm text-xs"
        placeholder="search by label or answer"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {rows.length === 0 ? (
        <EmptyText>
          Nothing remembered yet; the bank fills as you submit forms.
        </EmptyText>
      ) : (
        <Ledger minW={760}>
          <LedgerHead>
            <Th>Label</Th>
            <Th>Kind</Th>
            <Th>Answer</Th>
            <Th right>Used</Th>
            <Th right>Last used</Th>
            <Th />
          </LedgerHead>
          <tbody>
            {shown.map((r) => (
              <AnswerRow
                key={r.id}
                r={r}
                onChange={(next) =>
                  setRows(
                    (prev) =>
                      prev?.map((x) => (x.id === next.id ? next : x)) ?? prev,
                  )
                }
                onForget={() =>
                  setRows((prev) => prev?.filter((x) => x.id !== r.id) ?? prev)
                }
              />
            ))}
          </tbody>
        </Ledger>
      )}
    </div>
  )
}

function AnswerRow({
  r,
  onChange,
  onForget,
}: {
  r: RememberedAnswer
  onChange: (next: RememberedAnswer) => void
  onForget: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(r.value)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => setDraft(r.value), [r.value])
  // Keeps whatever was typed on failure: a save is retried, never
  // silently discarded, so the person never has to retype an answer
  // because the request that would have stored it failed. Editing stays
  // open on failure so the retry action (and the draft it retries with)
  // remains reachable.
  const attemptSave = (v: string) => {
    setError(null)
    putAnswer(r.id, v)
      .then((next) => {
        onChange({ ...r, ...next })
        setEditing(false)
      })
      .catch((e: unknown) => {
        const message =
          e instanceof Error && e.message ? e.message : 'something went wrong'
        setError(message)
        toast.error(`Not saved: ${message}`)
      })
  }
  const save = () => {
    const v = draft.trim()
    if (v === '' || v === r.value) {
      setDraft(r.value)
      setEditing(false)
      return
    }
    attemptSave(v)
  }
  const cancel = () => {
    setDraft(r.value)
    setError(null)
    setEditing(false)
  }
  return (
    <Tr>
      <Td className="text-sm text-[var(--x-ink)]">{r.label}</Td>
      <Td>
        <Tag tone="quiet">{r.kind}</Tag>
      </Td>
      {/* `relative` lets the failure Notice sit in an absolutely
          positioned slot below the cell rather than growing it, so
          this row's height never depends on whether a save has
          failed. */}
      <Td className="relative min-w-[16rem]">
        {editing ? (
          <Input
            autoFocus
            aria-label={`Answer for ${r.label}`}
            className="h-7 w-full text-xs"
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value)
              if (error) setError(null)
            }}
            onBlur={save}
            onKeyDown={(e) => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
              if (e.key === 'Escape') cancel()
            }}
          />
        ) : (
          <span className="text-sm break-words text-[var(--x-ink)]">
            {r.value}
          </span>
        )}
        {error && (
          <Notice
            tone="danger"
            className="absolute inset-x-0 top-full z-10 mt-1.5"
            actions={
              <Btn size="sm" onClick={() => attemptSave(draft.trim())}>
                Retry
              </Btn>
            }
          >
            {error}
          </Notice>
        )}
      </Td>
      <Td num className="text-xs tabular-nums">
        {fmtInt(r.times_used)}
      </Td>
      <Td num nowrap className="text-xs text-[var(--x-slate)]">
        {r.last_used_at ? fmtDateTime(r.last_used_at) : ''}
      </Td>
      <Td>
        <div className="flex items-center justify-end gap-1">
          {!editing && (
            <Btn
              size="sm"
              variant="ghost"
              aria-label={`Edit answer for ${r.label}`}
              onClick={() => setEditing(true)}
            >
              <Pencil className="h-3.5 w-3.5" strokeWidth={1.5} />
            </Btn>
          )}
          <ConfirmBtn
            size="sm"
            variant="ghost"
            aria-label="Forget this answer"
            confirm="Forget this answer?"
            onConfirm={() =>
              deleteAnswer(r.id)
                .then(onForget)
                .catch(() => toast.error('could not forget that answer'))
            }
          >
            <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
          </ConfirmBtn>
        </div>
      </Td>
    </Tr>
  )
}
