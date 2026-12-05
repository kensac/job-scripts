'use client'

import { useEffect, useState, type ChangeEvent } from 'react'
import {
  Btn,
  DrawerSection,
  Input,
  LabeledField,
  Notice,
  TextArea,
} from '@/app/admin/ui/kit'
import type { JobDetail, JobPatch } from '@/lib/jobs/tracker/types'

/** What a patch attempt resolved to: a failed write must say so and stay
 *  retryable, so the caller reports the server's own message rather than
 *  just throwing a toast. */
export type SaveResult = { ok: true } | { ok: false; message: string }

/** Draft state for a field that saves on blur. A prop update (the
 *  optimistic patch, a rollback) must not overwrite an in-progress edit,
 *  the same rule as the application panel's draft box, so the resync waits
 *  until the box is neither focused nor holding an unsaved/unconfirmed
 *  change. A failed save is rolled back by the parent (the `value` prop
 *  reverts), and the field shows the server's reason with a Retry that
 *  resubmits the exact value that failed, not whatever is left in the box. */
function useSaveOnBlur(
  value: string | null,
  save: (value: string | null) => Promise<SaveResult>,
) {
  const [draft, setDraft] = useState(value ?? '')
  const [focused, setFocused] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [retryValue, setRetryValue] = useState<string | null>(null)
  useEffect(() => {
    if (focused || dirty) return
    setDraft(value ?? '')
  }, [value, focused, dirty])

  const attempt = (next: string | null) => {
    setError(null)
    save(next).then((r) => {
      if (!r.ok) {
        setRetryValue(next)
        setError(r.message)
      } else {
        setDirty(false)
      }
    })
  }

  return {
    fieldProps: {
      value: draft,
      onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        setDraft(e.target.value)
        setDirty(true)
        if (error) setError(null)
      },
      onFocus: () => setFocused(true),
      onBlur: () => {
        setFocused(false)
        if (draft.trim() === (value ?? '')) {
          setDirty(false)
          return
        }
        attempt(draft.trim() || null)
      },
    },
    failure: error && (
      <Notice
        tone="danger"
        className="mt-1.5"
        actions={
          <Btn size="sm" onClick={() => attempt(retryValue)}>
            Retry
          </Btn>
        }
      >
        {error}
      </Notice>
    ),
  }
}

/** One-line field in the your-row section. */
function RowField({
  label,
  field,
  value,
  onSave,
}: {
  label: string
  field: keyof JobPatch
  value: string | null
  onSave: (field: keyof JobPatch, value: string | null) => Promise<SaveResult>
}) {
  const { fieldProps, failure } = useSaveOnBlur(value, (next) =>
    onSave(field, next),
  )
  return (
    <LabeledField label={label} htmlFor={`jd-${field}`}>
      <Input id={`jd-${field}`} className="w-full" {...fieldProps} />
      {failure}
    </LabeledField>
  )
}

/** The notes textarea in the your-row section. */
function NotesField({
  value,
  onSave,
}: {
  value: string | null
  onSave: (value: string | null) => Promise<SaveResult>
}) {
  const { fieldProps, failure } = useSaveOnBlur(value, onSave)
  return (
    <>
      <TextArea
        id="jd-notes"
        className="h-20 w-full"
        placeholder="your notes on this application"
        {...fieldProps}
      />
      {failure}
    </>
  )
}

/** The user's own fields on this job: recruiter, documents, connections
 *  and notes. */
export function YourRowSection({
  row,
  saveField,
}: {
  row: JobDetail['row']
  saveField: (
    field: keyof JobPatch,
    value: string | null,
  ) => Promise<SaveResult>
}) {
  return (
    <DrawerSection label="Your row">
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
        <RowField
          label="Recruiter"
          field="recruiter"
          value={row?.recruiter ?? null}
          onSave={saveField}
        />
        <RowField
          label="Documents"
          field="documents"
          value={row?.documents ?? null}
          onSave={saveField}
        />
        <RowField
          label="Connection 1"
          field="connection1"
          value={row?.connection1 ?? null}
          onSave={saveField}
        />
        <RowField
          label="Connection 2"
          field="connection2"
          value={row?.connection2 ?? null}
          onSave={saveField}
        />
      </div>
      <div className="mt-3">
        <LabeledField label="Notes" htmlFor="jd-notes">
          <NotesField
            value={row?.notes ?? null}
            onSave={(v) => saveField('notes', v)}
          />
        </LabeledField>
      </div>
    </DrawerSection>
  )
}
