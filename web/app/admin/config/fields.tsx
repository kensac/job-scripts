'use client'

import { useState } from 'react'
import { Save, Undo2 } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { humanize } from '@/app/admin/lib/format'
import {
  EXTENSION_FEATURES,
  ExtensionPolicyField,
} from '@/app/admin/components/extension-policy-field'
import {
  Btn,
  ConfirmBtn,
  Input,
  Menu,
  SwitchX,
  TextArea,
} from '@/app/admin/ui/kit'

/** What a number counts (api.config_types.Unit). A unit this build has
 *  not heard of is shown as the API spelled it. */
export type Unit =
  | 'seconds'
  | 'minutes'
  | 'hours'
  | 'days'
  | 'hour_of_day'
  | 'usd'
  | 'tokens'
  | 'megabytes'
  | 'characters'
  | 'per_hour'
  | 'per_minute'

/** One entry of GET /admin/config's `keys`, as the page reads it. Every
 *  field past `type` is optional on the wire so a key served without it
 *  still renders: the page derives a label, files it as basic, and offers
 *  no bounds. */
export interface ConfigKeyDef {
  type: string
  help: string
  label: string
  choices: Array<string | number>
  kind?: string
  section?: string
  group?: string
  unit?: string
  minimum?: number
  maximum?: number
  tier: 'basic' | 'advanced'
  default?: unknown
}

export type Control =
  | 'switch'
  | 'menu'
  | 'number'
  | 'line'
  | 'chips'
  | 'text'
  | 'form'
  | 'json'
  | 'table'
  | 'policy'
  | 'readonly'

/** The controls too tall to sit in a row: the row shows what the value
 *  amounts to and opens the editor underneath on demand. */
export const EXPANDS: ReadonlySet<Control> = new Set<Control>([
  'text',
  'form',
  'json',
  'table',
  'policy',
])

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

/** An object whose every field is a string, number or switch: one labelled
 *  input per field does what a JSON box did, without the braces. */
function isFlatRecord(
  v: unknown,
): v is Record<string, string | number | boolean> {
  return (
    isRecord(v) &&
    Object.keys(v).length > 0 &&
    Object.values(v).every((x) =>
      ['string', 'number', 'boolean'].includes(typeof x),
    )
  )
}

/** Which control edits this key. The registry decides, `kind` first and
 *  then the value type; nothing here names a key or reads the help
 *  sentence. A structured value with no control of its own is JSON. */
export function controlFor(def: ConfigKeyDef): Control {
  if (def.kind === 'policy') return 'policy'
  if (def.kind === 'groups') return 'chips'
  if (def.kind === 'hosts') return 'table'
  if (def.kind === 'text') return 'text'
  if (def.kind === 'json' && isFlatRecord(def.default)) return 'form'
  if (def.kind === 'columns' || def.kind === 'json') return 'json'
  if (def.type === 'bool') return 'switch'
  if (def.choices.length > 0) return 'menu'
  if (def.type === 'int' || def.type === 'float') return 'number'
  if (def.type === 'str') return 'line'
  if (def.type === 'list' || def.type === 'dict') return 'json'
  return 'readonly'
}

/** Sentence one carries the fact; the rest is the derivation, and goes
 *  behind a Hint rather than into a paragraph per row. */
export function splitHelp(help: string): [string, string | null] {
  const trimmed = help.trim()
  const match = /^([\s\S]+?[.!?])\s+(\S[\s\S]*)$/.exec(trimmed)
  return match ? [match[1], match[2]] : [trimmed, null]
}

const str = (v: unknown): string | undefined =>
  typeof v === 'string' && v.trim() !== '' ? v : undefined
const num = (v: unknown): number | undefined =>
  typeof v === 'number' && Number.isFinite(v) ? v : undefined

/** One served registry entry, read field by field: a field this build does
 *  not get is a field it does without, never a reason to drop the key. */
export function parseKey(k: string, v: unknown): ConfigKeyDef | null {
  const def = v as Record<string, unknown> | null
  if (typeof def?.type !== 'string') return null
  return {
    type: def.type,
    help: typeof def.help === 'string' ? def.help : '',
    label: str(def.label) ?? humanize(k),
    // Text choices, or a number key's own (number_choices): one list to
    // the page, whose menu sends each back as the type it was served as.
    choices: [
      ...(Array.isArray(def.choices) ? def.choices : []),
      ...(Array.isArray(def.number_choices) ? def.number_choices : []),
    ].filter(
      (c): c is string | number =>
        typeof c === 'string' || typeof c === 'number',
    ),
    kind: str(def.kind),
    section: str(def.section),
    group: str(def.group),
    unit: str(def.unit),
    minimum: num(def.minimum),
    maximum: num(def.maximum),
    // A key served without a tier is shown, not hidden behind a switch
    // nobody knows to turn.
    tier: def.tier === 'advanced' ? 'advanced' : 'basic',
    // A key whose default is absent is a key this build cannot call
    // changed; it says nothing rather than guessing.
    default: 'default' in def ? def.default : undefined,
  }
}

/** Key order is not value identity: a jsonb column returns an object's
 *  keys in its own order, so comparing a stored policy to the registry
 *  default through plain JSON.stringify marked untouched keys changed. */
export function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(',')}]`
  if (isRecord(value)) {
    return `{${Object.keys(value)
      .sort()
      .map((k) => `${JSON.stringify(k)}:${stableJson(value[k])}`)
      .join(',')}}`
  }
  return JSON.stringify(value) ?? 'null'
}

const DURATION: Record<string, number> = {
  seconds: 1,
  minutes: 60,
  hours: 3600,
  days: 86400,
}

/** A duration said in the largest unit it divides into exactly, when that
 *  is larger than the one it is stored in: 168 hours is 7 days. Null when
 *  there is nothing to add. */
export function wholerDuration(
  value: number,
  unit: string | undefined,
): { count: number; unit: 'minutes' | 'hours' | 'days' } | null {
  const base = unit ? DURATION[unit] : undefined
  if (!base || !Number.isInteger(value) || value <= 0) return null
  const seconds = value * base
  for (const larger of ['days', 'hours', 'minutes'] as const) {
    if (DURATION[larger] > base && seconds % DURATION[larger] === 0)
      return { count: seconds / DURATION[larger], unit: larger }
  }
  return null
}

/** Why a typed number cannot be saved, or null when it can. The same
 *  bounds the API enforces, checked first so a typo costs no request. */
export function numberProblem(
  draft: string,
  def: Pick<ConfigKeyDef, 'type' | 'minimum' | 'maximum'>,
): { reason: 'number' | 'whole' | 'min' | 'max'; bound?: number } | null {
  const trimmed = draft.trim()
  const n = Number(trimmed)
  if (trimmed === '' || !Number.isFinite(n)) return { reason: 'number' }
  if (def.type === 'int' && !Number.isInteger(n)) return { reason: 'whole' }
  if (def.minimum !== undefined && n < def.minimum)
    return { reason: 'min', bound: def.minimum }
  if (def.maximum !== undefined && n > def.maximum)
    return { reason: 'max', bound: def.maximum }
  return null
}

/** Props every control takes. `onSave` resolves whether the API kept the
 *  value; a control keeps what was typed until it did. `report` puts a
 *  problem found before any request under the field, where the API's own
 *  refusal goes too. */
interface FieldProps {
  id: string
  label: string
  def: ConfigKeyDef
  value: unknown
  busy: boolean
  /** The id of the sentence under the row saying what is wrong, or
   *  undefined while nothing is. */
  errorId: string | undefined
  onSave: (value: unknown) => Promise<boolean>
  report: (problem: string | null) => void
}

/* ------------------------------------------------------------ the row */

/** What the row says about a value whose editor is folded away: the one
 *  fact that tells you whether to open it. */
export function Summary({
  control,
  value,
}: {
  control: Control
  value: unknown
}) {
  const t = useTranslations('Config.summary')
  if (control === 'text') {
    const text = typeof value === 'string' ? value : ''
    return text === '' ? t('builtIn') : t('characters', { count: text.length })
  }
  if (control === 'policy') {
    const policy = isRecord(value) ? value : {}
    const features = isRecord(policy.features) ? policy.features : {}
    const off = Array.isArray(policy.disabled_adapters)
      ? policy.disabled_adapters.length
      : 0
    return t('policy', {
      on: EXTENSION_FEATURES.filter((f) => features[f] !== false).length,
      total: EXTENSION_FEATURES.length,
      off,
    })
  }
  if (control === 'form' && isRecord(value)) {
    const set = Object.values(value).filter((v) => v !== '' && v !== null)
    return t('fields', { set: set.length, total: Object.keys(value).length })
  }
  const n = Array.isArray(value)
    ? value.length
    : isRecord(value)
      ? Object.keys(value).length
      : 0
  return t('entries', { count: n })
}

/** The words after a number: "hours", "an hour", "tokens". */
function UnitWords({ unit, value }: { unit: string; value: number }) {
  const t = useTranslations('Config.units')
  if (!t.has(unit as never)) return <>{unit}</>
  return <>{t(unit as never, { count: value } as never)}</>
}

/** The quiet second reading of a number: 168 hours is 7 days, hour 17 is
 *  17:00, a million tokens has its commas. */
function NumberReading({ def, value }: { def: ConfigKeyDef; value: number }) {
  const t = useTranslations('Config')
  if (def.unit === 'hour_of_day')
    return <>{t('reading.clock', { hour: String(value).padStart(2, '0') })}</>
  const whole = wholerDuration(value, def.unit)
  if (whole)
    return (
      <>
        {t('reading.duration', {
          unit: t(`units.${whole.unit}`, { count: whole.count }),
          count: whole.count,
        })}
      </>
    )
  if (Math.abs(value) >= 10_000) return <>{t('reading.grouped', { value })}</>
  return null
}

/**
 * The control that fits on the row itself. Switches and menus write on the
 * spot (the gesture IS the decision); a typed value keeps Save and Revert
 * beside it, saves on Enter, and keeps what was typed when it is refused.
 */
export function InlineControl(props: FieldProps & { control: Control }) {
  const { control } = props
  if (control === 'switch') return <SwitchField {...props} />
  if (control === 'menu') return <MenuField {...props} />
  if (control === 'chips') return <ChipsField {...props} />
  if (control === 'number' || control === 'line')
    return <TypedField {...props} number={control === 'number'} />
  return <ReadonlyField {...props} />
}

function SwitchField({ label, value, busy, onSave }: FieldProps) {
  const t = useTranslations('Config')
  return (
    <span className="flex items-center gap-2">
      <SwitchX
        aria-label={label}
        checked={value === true}
        disabled={busy}
        onCheckedChange={(v) => void onSave(v)}
      />
      <span className="text-xs text-[var(--x-slate)]" aria-hidden="true">
        {value === true ? t('on') : t('off')}
      </span>
    </span>
  )
}

function MenuField({ label, def, value, busy, onSave }: FieldProps) {
  const t = useTranslations('Config.units')
  // The menu speaks strings; a numeric choice goes back as the number it
  // was served as.
  const byText = new Map(def.choices.map((c) => [String(c), c]))
  const name = (c: string | number) =>
    typeof c === 'number' && def.unit && t.has(def.unit as never)
      ? `${c} ${t(def.unit as never, { count: c } as never)}`
      : humanize(String(c))
  return (
    <Menu
      required
      value={value === undefined || value === null ? null : String(value)}
      onChange={(v) => {
        if (v === null || v === String(value)) return
        void onSave(byText.get(v) ?? v)
      }}
      label={label}
      placeholder={label}
      className={busy ? 'pointer-events-none' : ''}
      options={def.choices.map((c) => ({ value: String(c), label: name(c) }))}
    />
  )
}

function ChipsField({ label, value, busy, onSave }: FieldProps) {
  const t = useTranslations('Config')
  const [adding, setAdding] = useState('')
  const items = Array.isArray(value)
    ? value.filter((x): x is string => typeof x === 'string')
    : []
  return (
    <span className="flex max-w-full flex-wrap items-center justify-end gap-1.5">
      {items.map((item) => (
        <span
          key={item}
          className="inline-flex max-w-full min-w-0 items-center gap-1 rounded border border-[var(--x-hair)] px-1.5 py-px text-xs text-[var(--x-ink)]"
        >
          <span className="min-w-0 break-all">
            {item === '*' ? t('everyone') : item}
          </span>
          <button
            type="button"
            aria-label={t('remove', { item })}
            className="relative min-h-6 min-w-6 shrink-0 text-[var(--x-ash)] hover:text-[var(--x-danger)]"
            disabled={busy}
            onClick={() => void onSave(items.filter((x) => x !== item))}
          >
            {t('times')}
          </button>
        </span>
      ))}
      {items.length === 0 && (
        <span className="text-xs text-[var(--x-ash)]">{t('noGroups')}</span>
      )}
      <Input
        aria-label={t('addTo', { label })}
        className="w-32 max-w-full text-xs"
        placeholder={t('addGroup')}
        value={adding}
        disabled={busy}
        onChange={(e) => setAdding(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return
          const v = adding.trim()
          if (!v || items.includes(v)) return
          void onSave([...items, v]).then((ok) => {
            if (ok) setAdding('')
          })
        }}
      />
    </span>
  )
}

function TypedField({
  id,
  label,
  def,
  value,
  busy,
  errorId,
  onSave,
  report,
  number,
}: FieldProps & { number: boolean }) {
  const t = useTranslations('Config')
  const [draft, setDraft] = useState<string | null>(null)
  const current = value === undefined || value === null ? '' : String(value)
  const shown = draft ?? current
  const dirty = draft !== null && draft.trim() !== current
  const revert = () => {
    setDraft(null)
    report(null)
  }
  const commit = () => {
    if (!dirty || draft === null || busy) return
    if (number) {
      const problem = numberProblem(draft, def)
      if (problem) {
        const bound = problem.bound ?? 0
        report(
          problem.reason === 'min'
            ? t('invalid.min', { bound })
            : problem.reason === 'max'
              ? t('invalid.max', { bound })
              : problem.reason === 'whole'
                ? t('invalid.whole')
                : t('invalid.number'),
        )
        return
      }
    }
    const next = number ? Number(draft.trim()) : draft.trim()
    // The draft goes only once the API has kept the value, so a refusal
    // leaves what was typed in place to fix.
    void onSave(next).then((ok) => {
      if (ok) setDraft(null)
    })
  }
  const shownNumber = Number(shown)
  return (
    <span className="flex max-w-full flex-wrap items-center justify-end gap-2">
      <span className="flex items-center gap-1.5">
        {number && def.unit === 'usd' && (
          <span className="text-sm text-[var(--x-slate)]" aria-hidden="true">
            {t('dollar')}
          </span>
        )}
        <Input
          id={id}
          aria-label={label}
          aria-invalid={errorId ? true : undefined}
          aria-describedby={errorId}
          className={
            number ? 'w-28 text-right tabular-nums' : 'w-56 max-w-full'
          }
          type={number ? 'number' : 'text'}
          inputMode={
            number ? (def.type === 'int' ? 'numeric' : 'decimal') : undefined
          }
          min={number ? def.minimum : undefined}
          max={number ? def.maximum : undefined}
          step={number && def.type === 'int' ? 1 : undefined}
          value={shown}
          onChange={(e) => {
            setDraft(e.target.value)
            if (errorId) report(null)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') revert()
            if (e.key === 'Enter') commit()
          }}
        />
        {number &&
          def.unit &&
          def.unit !== 'usd' &&
          def.unit !== 'hour_of_day' && (
            <span className="text-xs text-[var(--x-slate)]">
              <UnitWords
                unit={def.unit}
                value={Number.isFinite(shownNumber) ? shownNumber : 0}
              />
            </span>
          )}
      </span>
      {number && !dirty && typeof value === 'number' && (
        <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
          <NumberReading def={def} value={value} />
        </span>
      )}
      {dirty && (
        <>
          <Btn size="sm" variant="primary" disabled={busy} onClick={commit}>
            <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('save')}
          </Btn>
          <Btn size="sm" onClick={revert}>
            <Undo2 className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('revert')}
          </Btn>
        </>
      )}
    </span>
  )
}

/** A type this build has never heard of reads as data rather than offering
 *  a write it cannot shape. */
function ReadonlyField({ def, value }: FieldProps) {
  const t = useTranslations('Config')
  return (
    <span className="font-mono text-xs text-[var(--x-ash)]">
      {t('readonly', { value: JSON.stringify(value), type: def.type })}
    </span>
  )
}

/* --------------------------------------------------------- the editor */

/** The expanded editor for the tall controls, rendered under the row that
 *  opened it and full width. */
export function ExpandedEditor(props: FieldProps & { control: Control }) {
  const { control, value, busy, onSave } = props
  if (control === 'policy') {
    return <ExtensionPolicyField value={value} busy={busy} onSave={onSave} />
  }
  if (control === 'table') return <TableEditor {...props} />
  if (control === 'form') return <FormEditor {...props} />
  return <TextEditor {...props} json={control === 'json'} />
}

function TextEditor({
  id,
  label,
  value,
  busy,
  errorId,
  onSave,
  report,
  json,
}: FieldProps & { json: boolean }) {
  const t = useTranslations('Config')
  const current = json
    ? JSON.stringify(value ?? null, null, 2)
    : typeof value === 'string'
      ? value
      : ''
  const [draft, setDraft] = useState<string | null>(null)
  const shown = draft ?? current
  const dirty = draft !== null && draft.trim() !== current.trim()
  const commit = () => {
    if (draft === null) return
    let next: unknown = draft.trim()
    if (json) {
      try {
        next = JSON.parse(draft)
      } catch {
        report(t('invalid.json'))
        return
      }
    }
    void onSave(next).then((ok) => {
      if (ok) setDraft(null)
    })
  }
  return (
    <div className="flex flex-col gap-2">
      <TextArea
        id={id}
        aria-label={label}
        aria-invalid={errorId ? true : undefined}
        aria-describedby={errorId}
        className={
          json ? 'h-64 w-full font-mono text-xs' : 'h-48 w-full text-sm'
        }
        spellCheck={!json}
        placeholder={json ? undefined : t('builtInPlaceholder')}
        value={shown}
        onChange={(e) => {
          setDraft(e.target.value)
          if (errorId) report(null)
        }}
      />
      <div className="flex flex-wrap items-center gap-2">
        <Btn variant="primary" disabled={busy || !dirty} onClick={commit}>
          <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('save')}
        </Btn>
        <Btn
          disabled={!dirty}
          onClick={() => {
            setDraft(null)
            report(null)
          }}
        >
          <Undo2 className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('revert')}
        </Btn>
        <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
          {json
            ? t('jsonNote')
            : t('textNote', {
                count: shown.length,
                builtIn: current === '' ? 'true' : 'false',
              })}
        </span>
      </div>
    </div>
  )
}

/** A flat object (an endpoint's url, model and sizes): one labelled input
 *  per field, saved whole. */
function FormEditor({
  id,
  def,
  value,
  busy,
  errorId,
  onSave,
  report,
}: FieldProps) {
  const t = useTranslations('Config')
  const base: Record<string, unknown> = {
    ...(isRecord(def.default) ? def.default : {}),
    ...(isRecord(value) ? value : {}),
  }
  const [drafts, setDrafts] = useState<Record<string, string | boolean>>({})
  const fields = Object.keys(base)
  const dirty = Object.keys(drafts).length > 0
  const commit = () => {
    const next: Record<string, unknown> = { ...base }
    for (const [field, draft] of Object.entries(drafts)) {
      const was = base[field]
      if (typeof was === 'number') {
        const problem = numberProblem(String(draft), { type: 'float' })
        if (problem) {
          report(t('invalid.field', { field: humanize(field) }))
          return
        }
        next[field] = Number(String(draft).trim())
      } else {
        next[field] = typeof draft === 'string' ? draft.trim() : draft
      }
    }
    void onSave(next).then((ok) => {
      if (ok) setDrafts({})
    })
  }
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {fields.map((field) => {
          const was = base[field]
          const fieldId = `${id}-${field}`
          if (typeof was === 'boolean') {
            const on = (drafts[field] ?? was) === true
            return (
              <span key={field} className="flex items-center gap-2 text-sm">
                <SwitchX
                  aria-label={humanize(field)}
                  checked={on}
                  disabled={busy}
                  onCheckedChange={(v) =>
                    setDrafts((prev) => ({ ...prev, [field]: v }))
                  }
                />
                {humanize(field)}
              </span>
            )
          }
          return (
            <label
              key={field}
              htmlFor={fieldId}
              className="flex flex-col gap-1 text-xs text-[var(--x-slate)]"
            >
              {humanize(field)}
              <Input
                id={fieldId}
                aria-invalid={errorId ? true : undefined}
                aria-describedby={errorId}
                className={
                  typeof was === 'number'
                    ? 'w-32 text-right tabular-nums'
                    : 'w-full font-mono text-xs'
                }
                type={typeof was === 'number' ? 'number' : 'text'}
                value={String(drafts[field] ?? was ?? '')}
                onChange={(e) => {
                  setDrafts((prev) => ({ ...prev, [field]: e.target.value }))
                  if (errorId) report(null)
                }}
              />
            </label>
          )
        })}
      </div>
      <div className="flex items-center gap-2">
        <Btn variant="primary" disabled={busy || !dirty} onClick={commit}>
          <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('save')}
        </Btn>
        <Btn
          disabled={!dirty}
          onClick={() => {
            setDrafts({})
            report(null)
          }}
        >
          <Undo2 className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('revert')}
        </Btn>
      </div>
    </div>
  )
}

/** Names to whole numbers (host rates, host paces, worker slots), written
 *  whole. */
function TableEditor({ label, def, value, busy, onSave, report }: FieldProps) {
  const t = useTranslations('Config')
  const entries = isRecord(value) ? Object.entries(value) : []
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [newKey, setNewKey] = useState('')
  const [newVal, setNewVal] = useState('')
  // Every value is the API's PositiveInt; anything else is said under the
  // field and nothing is sent.
  const parse = (key: string, raw: string): number | null => {
    if (numberProblem(raw, { type: 'int', minimum: 1 })) {
      report(t('invalid.entry', { entry: key }))
      return null
    }
    return Number(raw.trim())
  }
  const stored = (over: Array<[string, unknown]>) =>
    Object.fromEntries(over) as Record<string, unknown>
  // Remove and Add write the stored values with their one change; a value
  // typed into another row is not saved by them, it waits for its own Save.
  const write = (next: Record<string, unknown>, after: () => void) => {
    void onSave(next).then((ok) => {
      if (ok) after()
    })
  }
  return (
    <div>
      <ul className="space-y-2">
        {entries.map(([key, v]) => (
          <li key={key} className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 font-mono text-xs break-all text-[var(--x-ink)]">
              {key}
            </span>
            <Input
              aria-label={t('valueFor', { entry: key })}
              className="w-24 text-right tabular-nums"
              type="number"
              inputMode="numeric"
              min={1}
              value={drafts[key] ?? String(v)}
              onChange={(e) => {
                setDrafts((prev) => ({ ...prev, [key]: e.target.value }))
                report(null)
              }}
            />
            {def.unit && (
              <span className="text-xs text-[var(--x-slate)]">
                <UnitWords unit={def.unit} value={Number(drafts[key] ?? v)} />
              </span>
            )}
            <ConfirmBtn
              variant="ghost"
              size="sm"
              confirm={t('removeConfirm')}
              disabled={busy}
              onConfirm={() =>
                write(stored(entries.filter(([x]) => x !== key)), () =>
                  setDrafts((prev) =>
                    Object.fromEntries(
                      Object.entries(prev).filter(([x]) => x !== key),
                    ),
                  ),
                )
              }
            >
              {t('removeEntry')}
            </ConfirmBtn>
          </li>
        ))}
        {entries.length === 0 && (
          <li className="text-xs text-[var(--x-ash)]">{t('noEntries')}</li>
        )}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--x-hair)] pt-3">
        <Input
          aria-label={t('newName', { label })}
          className="w-52 max-w-full font-mono text-xs"
          placeholder={t('newNamePlaceholder')}
          value={newKey}
          onChange={(e) => setNewKey(e.target.value)}
        />
        <Input
          aria-label={t('newValue', { label })}
          className="w-24 text-right tabular-nums"
          type="number"
          inputMode="numeric"
          min={1}
          value={newVal}
          onChange={(e) => setNewVal(e.target.value)}
        />
        <Btn
          disabled={busy || !newKey.trim() || !newVal.trim()}
          onClick={() => {
            const key = newKey.trim().toLowerCase()
            const parsed = parse(key, newVal)
            if (parsed === null) return
            write(stored([...entries, [key, parsed]]), () => {
              setNewKey('')
              setNewVal('')
            })
          }}
        >
          {t('add')}
        </Btn>
        {entries.length > 0 && (
          <Btn
            variant="primary"
            disabled={busy || Object.keys(drafts).length === 0}
            onClick={() => {
              const next = stored(entries)
              for (const [key, raw] of Object.entries(drafts)) {
                const parsed = parse(key, raw)
                if (parsed === null) return
                next[key] = parsed
              }
              write(next, () => setDrafts({}))
            }}
          >
            <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> {t('saveValues')}
          </Btn>
        )}
      </div>
    </div>
  )
}
