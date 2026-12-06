'use client'

import { useState } from 'react'
import { Save, Undo2 } from 'lucide-react'
import { toast } from 'sonner'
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

/** One entry of GET /admin/config's `keys`. `kind`, `section` and
 *  `default` arrive from job-scripts #503; an API older than that serves
 *  the first three fields only and every reader here treats them as
 *  optional. */
export interface ConfigKeyDef {
  type: string
  help: string
  choices: string[]
  kind?: string
  section?: string
  default?: unknown
}

export type Control =
  | 'switch'
  | 'menu'
  | 'number'
  | 'line'
  | 'chips'
  | 'text'
  | 'json'
  | 'table'
  | 'policy'
  | 'readonly'

/** The four controls too tall to sit in a row: the row shows what the
 *  value amounts to and opens the editor underneath on demand. Four
 *  textareas and a rate table rendered inline is what made twenty
 *  settings unscannable. */
export const EXPANDS: ReadonlySet<Control> = new Set<Control>([
  'text',
  'json',
  'table',
  'policy',
])

/** Which control edits this key. The registry decides (`kind` first, then
 *  `type`); nothing here reads the help sentence, which is prose written
 *  for a person and changed whenever the copy is improved. */
export function controlFor(
  k: string,
  def: ConfigKeyDef,
  value: unknown,
): Control {
  if (k === 'extension_policy' || def.type === 'ExtensionPolicy')
    return 'policy'
  const kind = def.kind ?? inferKind(def, value)
  if (kind === 'groups') return 'chips'
  if (kind === 'hosts') return 'table'
  if (kind === 'columns' || kind === 'json') return 'json'
  if (kind === 'text') return 'text'
  if (def.type === 'bool') return 'switch'
  if (def.type === 'str') return def.choices.length > 0 ? 'menu' : 'line'
  if (def.type === 'int') return 'number'
  if (def.type === 'list') return 'chips'
  if (def.type === 'dict') return 'table'
  return 'readonly'
}

/** An API that does not serve `kind` yet: the VALUE's own shape decides.
 *  Retire this with the fallback in the page when every deployment is
 *  past job-scripts #503. */
function inferKind(def: ConfigKeyDef, value: unknown): string {
  if (def.type === 'list') {
    return Array.isArray(value) && value.some((x) => typeof x !== 'string')
      ? 'columns'
      : 'groups'
  }
  if (def.type === 'dict') return 'hosts'
  if (
    def.type === 'str' &&
    def.choices.length === 0 &&
    typeof value === 'string' &&
    (value.includes('\n') || value.length > 120)
  ) {
    return 'text'
  }
  return 'value'
}

/** What the row says about a value whose editor is folded away: the one
 *  fact that tells you whether to open it. */
export function summarize(control: Control, value: unknown): string {
  if (control === 'text') {
    const text = typeof value === 'string' ? value : ''
    return text === ''
      ? 'the built-in text is in use'
      : `${text.length} characters`
  }
  if (control === 'json') {
    const n = Array.isArray(value) ? value.length : 0
    return `${n} ${n === 1 ? 'entry' : 'entries'}`
  }
  if (control === 'table') {
    const n = isRecord(value) ? Object.keys(value).length : 0
    return n === 0 ? 'no entries' : `${n} ${n === 1 ? 'entry' : 'entries'}`
  }
  if (control === 'policy') {
    const policy = isRecord(value) ? value : {}
    const features = isRecord(policy.features) ? policy.features : {}
    const on = EXTENSION_FEATURES.filter((f) => features[f] !== false).length
    const off = Array.isArray(policy.disabled_adapters)
      ? policy.disabled_adapters.length
      : 0
    return `${on} of ${EXTENSION_FEATURES.length} features on · ${off} ${
      off === 1 ? 'adapter' : 'adapters'
    } off`
  }
  return ''
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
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

/* ------------------------------------------------------------ the row */

/**
 * The control that fits on the row itself. Switches, menus and chips
 * write on the spot (the gesture IS the decision); a typed value keeps
 * Save and Revert beside it, because a half-typed number is not a
 * decision and the field it replaces had no way back.
 */
export function InlineControl({
  k,
  def,
  control,
  value,
  busy,
  onSave,
}: {
  k: string
  def: ConfigKeyDef
  control: Control
  value: unknown
  busy: boolean
  /** Resolves whether the write was saved. */
  onSave: (value: unknown) => Promise<boolean>
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const [adding, setAdding] = useState('')

  if (control === 'switch') {
    return (
      <span className="flex items-center gap-2">
        <SwitchX
          aria-label={humanize(k)}
          checked={value === true}
          disabled={busy}
          onCheckedChange={(v) => onSave(v)}
        />
        <span className="text-xs text-[var(--x-slate)]">
          {value === true ? 'On' : 'Off'}
        </span>
      </span>
    )
  }

  if (control === 'menu') {
    return (
      <Menu
        required
        value={typeof value === 'string' ? value : null}
        onChange={(v) => {
          if (v !== null && v !== value) onSave(v)
        }}
        label={humanize(k)}
        placeholder={humanize(k)}
        className={busy ? 'pointer-events-none' : ''}
        options={def.choices.map((c) => ({ value: c, label: humanize(c) }))}
      />
    )
  }

  if (control === 'chips') {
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
            <span className="min-w-0 break-all">{item}</span>
            <button
              type="button"
              aria-label={`Remove ${item}`}
              className="relative min-h-6 min-w-6 shrink-0 text-[var(--x-ash)] hover:text-[var(--x-danger)]"
              disabled={busy}
              onClick={() => onSave(items.filter((x) => x !== item))}
            >
              ×
            </button>
          </span>
        ))}
        {items.length === 0 && (
          <span className="text-xs text-[var(--x-ash)]">empty</span>
        )}
        <Input
          aria-label={`Add to ${humanize(k)}`}
          className="w-32 max-w-full text-xs"
          placeholder="add…"
          value={adding}
          onChange={(e) => setAdding(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return
            const v = adding.trim()
            if (!v || items.includes(v)) return
            // Cleared once saved, so a refusal leaves it to fix.
            void onSave([...items, v]).then((ok) => {
              if (ok) setAdding('')
            })
          }}
        />
      </span>
    )
  }

  if (control === 'number' || control === 'line') {
    const current = value === undefined || value === null ? '' : String(value)
    const shown = draft ?? current
    const dirty = draft !== null && draft.trim() !== current
    return (
      <span className="flex max-w-full flex-wrap items-center justify-end gap-2">
        <Input
          aria-label={humanize(k)}
          className={
            control === 'number'
              ? 'w-24 text-right tabular-nums'
              : 'w-56 max-w-full'
          }
          inputMode={control === 'number' ? 'numeric' : undefined}
          value={shown}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') setDraft(null)
          }}
        />
        {dirty && (
          <>
            <Btn
              size="sm"
              variant="primary"
              disabled={busy}
              onClick={() => {
                const trimmed = (draft ?? '').trim()
                let next: unknown = trimmed
                if (control === 'number') {
                  const parsed = wholeNumber(trimmed)
                  if (parsed === null) {
                    toast.error(`${humanize(k)} takes a whole number`)
                    return
                  }
                  next = parsed
                }
                // The draft stays until the write is confirmed, so a
                // refusal leaves the typed value to fix and retry.
                void onSave(next).then((ok) => {
                  if (ok) setDraft(null)
                })
              }}
            >
              <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> Save
            </Btn>
            <Btn size="sm" onClick={() => setDraft(null)}>
              <Undo2 className="h-3.5 w-3.5" strokeWidth={1.5} /> Revert
            </Btn>
          </>
        )}
      </span>
    )
  }

  // A type this build has never heard of reads as data rather than
  // offering a write it cannot shape.
  return (
    <span className="font-mono text-xs text-[var(--x-ash)]">
      {JSON.stringify(value)} (a {def.type} key; this build cannot edit it)
    </span>
  )
}

/** A typed whole number, or null for anything else ("", "1.5", "abc"). */
function wholeNumber(raw: string): number | null {
  if (!/^-?\d+$/.test(raw)) return null
  const n = Number(raw)
  return Number.isSafeInteger(n) ? n : null
}

/* --------------------------------------------------------- the editor */

/** The expanded editor for the four tall controls, rendered under the row
 *  that opened it and full width, since that is what a paragraph, a
 *  layout and a rate table need. */
export function ExpandedEditor({
  k,
  def,
  control,
  value,
  busy,
  onSave,
}: {
  k: string
  def: ConfigKeyDef
  control: Control
  value: unknown
  busy: boolean
  /** Resolves whether the write was saved. */
  onSave: (value: unknown) => Promise<boolean>
}) {
  if (control === 'policy') {
    return <ExtensionPolicyField value={value} busy={busy} onSave={onSave} />
  }
  if (control === 'table') {
    const entries = isRecord(value) ? Object.entries(value) : []
    return (
      <TableEditor
        k={k}
        hosts={(def.kind ?? 'hosts') === 'hosts'}
        entries={entries}
        busy={busy}
        onSave={onSave}
      />
    )
  }
  return (
    <TextEditor
      k={k}
      control={control}
      value={value}
      busy={busy}
      onSave={onSave}
    />
  )
}

function TextEditor({
  k,
  control,
  value,
  busy,
  onSave,
}: {
  k: string
  control: Control
  value: unknown
  busy: boolean
  onSave: (value: unknown) => Promise<boolean>
}) {
  const json = control === 'json'
  const current = json
    ? JSON.stringify(Array.isArray(value) ? value : [], null, 2)
    : typeof value === 'string'
      ? value
      : ''
  const [draft, setDraft] = useState<string | null>(null)
  const shown = draft ?? current
  const dirty = draft !== null && draft.trim() !== current.trim()
  // The draft is dropped only once the write is confirmed, so a refusal
  // leaves the typed text in place to fix and retry.
  const commit = (next: unknown) => {
    void onSave(next).then((ok) => {
      if (ok) setDraft(null)
    })
  }
  return (
    <div className="flex flex-col gap-2">
      <TextArea
        aria-label={humanize(k)}
        className={
          json ? 'h-64 w-full font-mono text-xs' : 'h-48 w-full text-sm'
        }
        spellCheck={!json}
        placeholder={json ? undefined : 'empty means the built-in text'}
        value={shown}
        onChange={(e) => setDraft(e.target.value)}
      />
      <div className="flex items-center gap-2">
        <Btn
          variant="primary"
          disabled={busy || !dirty}
          onClick={() => {
            if (draft === null) return
            if (!json) {
              commit(draft.trim())
              return
            }
            let parsed: unknown
            try {
              parsed = JSON.parse(draft)
            } catch {
              toast.error('not valid JSON')
              return
            }
            if (!Array.isArray(parsed)) {
              toast.error('this key takes a JSON list')
              return
            }
            commit(parsed)
          }}
        >
          <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> Save
        </Btn>
        <Btn disabled={!dirty} onClick={() => setDraft(null)}>
          <Undo2 className="h-3.5 w-3.5" strokeWidth={1.5} /> Revert
        </Btn>
        <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
          {json
            ? `${Array.isArray(value) ? value.length : 0} entries · JSON list`
            : `${shown.length} characters${
                current === '' ? ' · the built-in text is in use' : ''
              }`}
        </span>
      </div>
    </div>
  )
}

/** String keys to values, written whole: host rates and paces, or a
 *  prompt hash's screen. */
function TableEditor({
  k,
  hosts,
  entries,
  busy,
  onSave,
}: {
  k: string
  /** A host table, whose every value is a positive whole number. */
  hosts: boolean
  entries: Array<[string, unknown]>
  busy: boolean
  onSave: (value: unknown) => Promise<boolean>
}) {
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [newKey, setNewKey] = useState('')
  const [newVal, setNewVal] = useState('')
  // A host table's value is the API's PositiveInt, checked strictly, so
  // "12" as text is refused; any other table's is the text typed.
  const parse = (key: string, raw: string): unknown => {
    if (!hosts) return raw.trim()
    const n = wholeNumber(raw.trim())
    if (n === null || n < 1) {
      toast.error(`${key} takes a whole number above zero`)
      return undefined
    }
    return n
  }
  const stored = (over: Array<[string, unknown]>) => Object.fromEntries(over)
  // Remove and Add write the stored values with their one change; a value
  // typed into another row is not saved by them, it waits for its own Save.
  const write = (value: Record<string, unknown>, after: () => void) => {
    void onSave(value).then((ok) => {
      if (ok) after()
    })
  }
  return (
    <div>
      <ul className="space-y-2">
        {entries.map(([key, v]) => (
          <li key={key} className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 font-mono text-xs text-[var(--x-ink)]">
              {key}
            </span>
            <Input
              aria-label={`Value for ${key}`}
              className="w-20 text-right tabular-nums"
              inputMode={hosts ? 'numeric' : undefined}
              value={drafts[key] ?? String(v)}
              onChange={(e) =>
                setDrafts((prev) => ({ ...prev, [key]: e.target.value }))
              }
            />
            <ConfirmBtn
              variant="ghost"
              size="sm"
              confirm="Remove?"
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
              Remove
            </ConfirmBtn>
          </li>
        ))}
        {entries.length === 0 && (
          <li className="text-xs text-[var(--x-ash)]">No entries.</li>
        )}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--x-hair)] pt-3">
        <Input
          aria-label={`New key for ${humanize(k)}`}
          className="w-52 font-mono text-xs"
          placeholder="key"
          value={newKey}
          onChange={(e) => setNewKey(e.target.value)}
        />
        <Input
          aria-label={`Value for the new ${humanize(k)} key`}
          className="w-20 text-right tabular-nums"
          inputMode={hosts ? 'numeric' : undefined}
          placeholder={hosts ? '12' : undefined}
          value={newVal}
          onChange={(e) => setNewVal(e.target.value)}
        />
        <Btn
          disabled={busy || !newKey.trim() || !newVal.trim()}
          onClick={() => {
            const key = newKey.trim().toLowerCase()
            const parsed = parse(key, newVal)
            if (parsed === undefined) return
            write(stored([...entries, [key, parsed]]), () => {
              setNewKey('')
              setNewVal('')
            })
          }}
        >
          Add
        </Btn>
        {entries.length > 0 && (
          <Btn
            variant="primary"
            disabled={busy || Object.keys(drafts).length === 0}
            onClick={() => {
              const out = stored(entries)
              for (const [key, raw] of Object.entries(drafts)) {
                const parsed = parse(key, raw)
                if (parsed === undefined) return
                out[key] = parsed
              }
              write(out, () => setDrafts({}))
            }}
          >
            <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> Save values
          </Btn>
        )}
      </div>
    </div>
  )
}
