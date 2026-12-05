'use client'

import { useCallback, useEffect, useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  Hint,
  Input,
  LoadState,
  Menu,
  Panel,
  PanelHead,
  Skeleton,
  SubLine,
  Tag,
  TextArea,
} from '@/app/admin/ui/kit'
import { LEDGER_STEP } from '@/app/admin/lib/ledger-step'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import {
  createBackground,
  deleteBackground,
  listBackground,
  replaceBackground,
} from '@/lib/jobs/tracker/client'
import {
  TrackerApiError,
  type BackgroundEntry,
  type BackgroundEntryInput,
  type BackgroundKind,
} from '@/lib/jobs/tracker/types'

/**
 * The person's own write-ups of their work (GET /user/background), which
 * every drafted answer reads beside the resume. By presence: an API without
 * the store answers 404 and the panel says so rather than showing nothing.
 */

// The server's bound on one body (api.apply.background.MAX_BODY_CHARS).
const MAX_BODY = 20_000

const KINDS: { value: BackgroundKind; label: string }[] = [
  { value: 'project', label: 'Project' },
  { value: 'experience', label: 'Role' },
  { value: 'story', label: 'Story' },
  { value: 'other', label: 'Other' },
]

const BLANK: BackgroundEntryInput = {
  kind: 'project',
  title: '',
  url: null,
  period: null,
  body: '',
}

function errorSentence(e: unknown): string {
  if (e instanceof TrackerApiError) {
    if (e.code === 'TITLE_TAKEN')
      return 'another write-up already has that title'
    return e.message
  }
  return 'something went wrong'
}

function clean(entry: BackgroundEntryInput): BackgroundEntryInput {
  return {
    kind: entry.kind,
    title: entry.title.trim(),
    url: entry.url?.trim() || null,
    period: entry.period?.trim() || null,
    body: entry.body.trim(),
  }
}

export function BackgroundPanel() {
  const [entries, setEntries] = useState<BackgroundEntry[] | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [open, setOpen] = useState<number | null>(null)
  const [draft, setDraft] = useState<BackgroundEntryInput>(BLANK)
  const [saving, setSaving] = useState(false)

  const load = useCallback(() => {
    setState('loading')
    listBackground(LEDGER_STEP)
      .then((rows) => {
        setEntries(rows)
        setState('ok')
      })
      .catch((e: unknown) =>
        setState(
          e instanceof TrackerApiError && e.status === 404
            ? 'missing'
            : 'error',
        ),
      )
  }, [])
  useEffect(load, [load])

  const add = () => {
    const entry = clean(draft)
    if (!entry.title || !entry.body) return
    setSaving(true)
    createBackground(entry)
      .then((row) => {
        setEntries((prev) => [...(prev ?? []), row])
        setDraft(BLANK)
        toast.success(`Saved ${row.title}.`)
      })
      .catch((e: unknown) => toast.error(`Not saved: ${errorSentence(e)}`))
      .finally(() => setSaving(false))
  }

  const replace = async (
    row: BackgroundEntry,
    next: BackgroundEntryInput,
  ): Promise<void> => {
    try {
      const saved = await replaceBackground(row.id, clean(next))
      setEntries((prev) =>
        prev ? prev.map((x) => (x.id === row.id ? saved : x)) : prev,
      )
      toast.success(`Saved ${saved.title}.`)
    } catch (e: unknown) {
      toast.error(`Not saved: ${errorSentence(e)}`)
      throw e
    }
  }

  const remove = (row: BackgroundEntry) => {
    deleteBackground(row.id)
      .then(() => {
        setEntries((prev) =>
          prev ? prev.filter((x) => x.id !== row.id) : prev,
        )
        toast.success(`Removed ${row.title}.`)
      })
      .catch((e: unknown) => toast.error(`Not removed: ${errorSentence(e)}`))
  }

  return (
    <Panel className="mb-4">
      <PanelHead
        title="Background"
        description={
          <>
            Write-ups of your projects, roles and stories, in your words. Every
            drafted answer reads all of them beside your resume.{' '}
            <Hint text="A resume has one line per project; a question like 'tell us about a project you're proud of' or 'how do you use AI day to day' needs the paragraph behind the line. Write what it is, what you did and decided, the stack, and results you can stand behind. The drafts use only what is written here, the resume and your profile, and never add to it.">
              details
            </Hint>
          </>
        }
      />

      {state === 'loading' && (
        <div className="mt-3 space-y-2">
          <Skeleton className="h-6 w-full" />
          <Skeleton className="h-6 w-full" />
        </div>
      )}
      {state === 'missing' && (
        <LoadState state="missing" noun="background write-ups" />
      )}
      {state === 'error' && <LoadState state="error" noun="your background" />}

      {state === 'ok' && entries && (
        <>
          {entries.length === 0 ? (
            <SubLine className="mt-3">
              No write-ups yet. Drafts are written from your resume and profile
              alone until you add one.
            </SubLine>
          ) : (
            <ul className="mt-3 divide-y divide-[var(--x-hair)]">
              {entries.map((row) => (
                <EntryRow
                  key={row.id}
                  row={row}
                  open={open === row.id}
                  onOpen={() => setOpen(open === row.id ? null : row.id)}
                  onSave={(next) => replace(row, next)}
                  onRemove={() => remove(row)}
                />
              ))}
            </ul>
          )}

          <div className="mt-4 border-t border-[var(--x-hair)] pt-3">
            <SubLine>Add a write-up</SubLine>
            <EntryFields value={draft} onChange={setDraft} disabled={saving} />
            <div className="mt-2">
              <Btn
                size="sm"
                variant="primary"
                disabled={
                  saving ||
                  draft.title.trim() === '' ||
                  draft.body.trim() === ''
                }
                onClick={add}
              >
                <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> Add
              </Btn>
            </div>
          </div>
        </>
      )}
    </Panel>
  )
}

function EntryRow({
  row,
  open,
  onOpen,
  onSave,
  onRemove,
}: {
  row: BackgroundEntry
  open: boolean
  onOpen: () => void
  onSave: (next: BackgroundEntryInput) => Promise<void>
  onRemove: () => void
}) {
  const [draft, setDraft] = useState<BackgroundEntryInput>(row)
  const [saving, setSaving] = useState(false)
  useEffect(() => setDraft(row), [row])
  const changed =
    JSON.stringify(clean(draft)) !==
    JSON.stringify(
      clean({
        kind: row.kind,
        title: row.title,
        url: row.url,
        period: row.period,
        body: row.body,
      }),
    )
  return (
    <li className="py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <Tag tone="quiet">
          {KINDS.find((k) => k.value === row.kind)?.label ?? row.kind}
        </Tag>
        <span className="min-w-0 text-sm break-words text-[var(--x-ink)]">
          {row.title}
        </span>
        {row.period && (
          <span className="text-[11px] text-[var(--x-slate)]">
            {row.period}
          </span>
        )}
        <span className="text-[11px] text-[var(--x-slate)] tabular-nums">
          {fmtInt(row.body.length)} chars · updated{' '}
          {fmtDateTime(row.updated_at)}
        </span>
        <span className="ml-auto flex items-center gap-2">
          <button
            type="button"
            className="text-[11px] text-[var(--x-slate)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
            onClick={onOpen}
          >
            {open ? 'hide' : 'edit'}
          </button>
          <ConfirmBtn
            size="sm"
            variant="ghost"
            aria-label={`Remove ${row.title}`}
            confirm={`Remove ${row.title}?`}
            onConfirm={onRemove}
          >
            <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />
          </ConfirmBtn>
        </span>
      </div>
      {open && (
        <>
          <EntryFields value={draft} onChange={setDraft} disabled={saving} />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Btn
              size="sm"
              variant="primary"
              disabled={
                saving ||
                !changed ||
                draft.title.trim() === '' ||
                draft.body.trim() === ''
              }
              onClick={() => {
                setSaving(true)
                onSave(draft)
                  .catch(() => {})
                  .finally(() => setSaving(false))
              }}
            >
              Save
            </Btn>
            {changed && (
              <Btn
                size="sm"
                variant="ghost"
                disabled={saving}
                onClick={() => setDraft(row)}
              >
                Discard changes
              </Btn>
            )}
          </div>
        </>
      )}
    </li>
  )
}

function EntryFields({
  value,
  onChange,
  disabled,
}: {
  value: BackgroundEntryInput
  onChange: (next: BackgroundEntryInput) => void
  disabled: boolean
}) {
  return (
    <>
      <div className="mt-2 grid gap-2 sm:grid-cols-[8rem_1fr]">
        <Menu
          label="Kind"
          required
          value={value.kind}
          options={KINDS}
          onChange={(v) =>
            onChange({ ...value, kind: (v as BackgroundKind) ?? 'project' })
          }
        />
        <Input
          aria-label="Title"
          placeholder="title, e.g. wikigraph: the Wikipedia link graph in Rust"
          maxLength={200}
          value={value.title}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, title: e.target.value })}
        />
      </div>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <Input
          aria-label="Link"
          placeholder="link (optional), e.g. a repository"
          maxLength={2000}
          value={value.url ?? ''}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, url: e.target.value })}
        />
        <Input
          aria-label="When"
          placeholder="when (optional), e.g. 2025-03 to now"
          maxLength={100}
          value={value.period ?? ''}
          disabled={disabled}
          onChange={(e) => onChange({ ...value, period: e.target.value })}
        />
      </div>
      <TextArea
        aria-label="Write-up"
        className="mt-2 h-48 w-full text-sm"
        placeholder="What it is, what you did and decided, the stack, and results you can stand behind."
        maxLength={MAX_BODY}
        value={value.body}
        disabled={disabled}
        onChange={(e) => onChange({ ...value, body: e.target.value })}
      />
      <SubLine className="mt-1 text-right tabular-nums">
        {fmtInt(value.body.length)} / {fmtInt(MAX_BODY)}
      </SubLine>
    </>
  )
}
