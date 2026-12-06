'use client'

import { useCallback, useState } from 'react'
import { toast } from 'sonner'
import { Input, LabeledField } from '@/app/admin/ui/kit'
import { getSettings, putSettings } from '@/lib/jobs/tracker/client'
import type { JobCriteria, TrackerSettings } from '@/lib/jobs/tracker/types'

function normalizeCriteria(c: JobCriteria | null | undefined) {
  return {
    date_posted_after: c?.date_posted_after ?? null,
    max_age_days: typeof c?.max_age_days === 'number' ? c.max_age_days : null,
    excluded_locations: c?.excluded_locations ?? [],
    included_locations: c?.included_locations ?? [],
  }
}

/** Chip list with an inline add box, for the criteria lists. */
function ChipEditor({
  label,
  hint,
  values,
  placeholder,
  onChange,
}: {
  label: string
  hint: string
  values: string[]
  placeholder: string
  onChange: (next: string[]) => void
}) {
  const [draft, setDraft] = useState('')
  const inputId = `chip-editor-${label.toLowerCase().replace(/\s+/g, '-')}`
  const add = () => {
    const v = draft.trim()
    if (!v || values.some((x) => x.toLowerCase() === v.toLowerCase())) {
      setDraft('')
      return
    }
    onChange([...values, v])
    setDraft('')
  }
  return (
    <LabeledField label={label} htmlFor={inputId} hint={hint}>
      <div className="flex flex-wrap items-center gap-1.5">
        {values.map((v) => (
          <span
            key={v}
            className="inline-flex items-center gap-1 rounded border border-[var(--x-hair)] bg-[var(--x-card)] px-1.5 py-px text-xs text-[var(--x-ink)]"
          >
            {v}
            <button
              type="button"
              aria-label={`Remove ${v}`}
              className="text-[var(--x-ash)] hover:text-[var(--x-danger)]"
              onClick={() => onChange(values.filter((x) => x !== v))}
            >
              ×
            </button>
          </span>
        ))}
        <Input
          id={inputId}
          aria-label={`Add to ${label}`}
          className="w-36 text-xs"
          placeholder={placeholder}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              add()
            }
          }}
          onBlur={add}
        />
      </div>
    </LabeledField>
  )
}

/**
 * The criteria editor, seeded from a settings read that succeeded. It is
 * never shown on a baseline nobody read: every save is a full replace, so
 * one edit over a guessed baseline would erase the rest of the account's
 * criteria.
 */
export function CriteriaEditor({
  settings,
  isAdmin,
}: {
  settings: TrackerSettings
  isAdmin: boolean
}) {
  // The maintainer's rule, enforced by the API at the settings write: postings
  // older than 30 days are not kept on a member's board, so 30 is the
  // most a member can set and the default when the field is empty.
  // Admins keep the full 1 to 365.
  const maxAgeCap = isAdmin ? 365 : 30
  const [criteria, setCriteria] = useState(() =>
    normalizeCriteria(settings.criteria),
  )
  // The date types like a field and saves like a field: the draft holds
  // keystrokes and the PUT happens on blur. Saving on every keystroke
  // sent each intermediate year as a real criterion, each one
  // refiltering the board and raising its own toast.
  const [dateDraft, setDateDraft] = useState<string | null>(null)
  // The rolling window is offered only where the API serves the key
  // (null on old rows once rolled): an older deploy would drop the write.
  const maxAgeServed =
    settings.criteria !== null &&
    settings.criteria !== undefined &&
    'max_age_days' in settings.criteria
  const [maxAgeDraft, setMaxAgeDraft] = useState<string | null>(null)

  // Criteria save is full-replace and takes effect immediately (pure SQL on
  // the server, no AI involved).
  const saveCriteria = useCallback(
    (next: ReturnType<typeof normalizeCriteria>) => {
      const prev = criteria
      setCriteria(next)
      putSettings({ criteria: next })
        .then(async (echo) => {
          // A 200 is not proof the newer fields saved: an API predating
          // the allowlist silently DROPS unknown criteria keys (pydantic
          // ignores extras) and still answers 200. The truth is what the
          // account holds after the write. PUT answers {ok: true} on the
          // fleet today and carries no criteria, and reading the echo
          // alone reported every non-empty allowlist as unsupported
          // although it had been stored (the maintainer hit exactly this), so a
          // fresh read stands in whenever the echo has no criteria.
          const saved = echo?.criteria ? echo : await getSettings()
          const ec = saved?.criteria
          const dropped =
            next.included_locations.length > 0 &&
            (ec?.included_locations?.length ?? 0) === 0
          if (dropped) {
            setCriteria(normalizeCriteria(ec))
            toast.error(
              'the running API does not support that criterion yet, so it was not saved',
            )
            return
          }
          toast.success('Criteria saved. Your board is already filtered.')
        })
        .catch((e: unknown) => {
          setCriteria(prev)
          const err = e as { code?: string; message?: string }
          // The API's own sentence for the posting-age cap, which names
          // the limit for this account.
          toast.error(
            err.code === 'MAX_AGE_DAYS' && err.message
              ? err.message
              : 'could not save your criteria',
          )
        })
    },
    [criteria],
  )

  return (
    <div className="space-y-3 rounded border border-[var(--x-hair)] p-3">
      <LabeledField
        label="Only postings after"
        htmlFor="filters-date-after"
        hint="Anything older never shows. Leave empty for no date rule."
      >
        <Input
          id="filters-date-after"
          aria-label="Only postings on or after this date"
          type="date"
          className="text-xs tabular-nums"
          // Draft + commit on blur: a typed year emits change
          // at every intermediate value, which was four
          // full-replace saves, four toasts, and four board
          // refilters per date.
          value={dateDraft ?? criteria.date_posted_after ?? ''}
          onChange={(e) => setDateDraft(e.target.value)}
          onBlur={() => {
            if (dateDraft === null) return
            const next = dateDraft || null
            setDateDraft(null)
            if (next !== (criteria.date_posted_after ?? null)) {
              saveCriteria({
                ...criteria,
                date_posted_after: next,
              })
            }
          }}
        />
      </LabeledField>
      {maxAgeServed && (
        <LabeledField
          label="Expire after"
          htmlFor="filters-max-age"
          hint={
            <>
              Postings older than this leave the board on their own: by the
              posted date, or the day we first saw the posting when the board
              gives none. Rows you have acted on stay.
              {isAdmin
                ? ' Empty means no expiry; 1 to 365.'
                : ' Empty means 30, the most your account can set; 1 to 30.'}
            </>
          }
        >
          <span className="flex items-center gap-2">
            <Input
              id="filters-max-age"
              aria-label="Expire postings older than this many days"
              inputMode="numeric"
              className="w-24 text-xs tabular-nums"
              placeholder={isAdmin ? 'days' : '30'}
              value={maxAgeDraft ?? criteria.max_age_days ?? ''}
              onChange={(e) => setMaxAgeDraft(e.target.value)}
              onBlur={() => {
                if (maxAgeDraft === null) return
                const text = maxAgeDraft.trim()
                setMaxAgeDraft(null)
                const n = text === '' ? null : Number(text)
                if (
                  n !== null &&
                  (!Number.isInteger(n) || n < 1 || n > maxAgeCap)
                ) {
                  toast.error(
                    isAdmin
                      ? 'Expiry is a whole number of days from 1 to 365.'
                      : 'Postings older than 30 days are not kept on your board; 30 is the most your account can set.',
                  )
                  return
                }
                if (n !== (criteria.max_age_days ?? null)) {
                  saveCriteria({ ...criteria, max_age_days: n })
                }
              }}
            />
            <span className="text-xs text-[var(--x-slate)]">days</span>
          </span>
        </LabeledField>
      )}
      <ChipEditor
        label="Excluded locations"
        hint='Matched by PLACE, not by wording: "Canada" drops Toronto, "United States" drops every US city, a bare "Remote" drops remote postings.'
        placeholder="add a place…"
        values={criteria.excluded_locations}
        onChange={(next) =>
          saveCriteria({ ...criteria, excluded_locations: next })
        }
      />
      <ChipEditor
        label="Only these locations"
        hint='If set, only postings in at least one of these places show ("UK" takes London, "Remote" takes remote roles); a posting listing no location stays. Empty means everywhere.'
        placeholder="add a place…"
        values={criteria.included_locations}
        onChange={(next) =>
          saveCriteria({ ...criteria, included_locations: next })
        }
      />
    </div>
  )
}
