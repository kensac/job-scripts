'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { errorMessage, humanize } from '@/app/admin/lib/format'
import { ConfigHistory } from '../components/config-history'
import {
  ConfirmBtn,
  Btn,
  EmptyText,
  Hint,
  LoadState,
  PageHeader,
  Panel,
  SectionLabel,
  Skeleton,
  TabRow,
  Tag,
  Toolbar,
} from '../ui/kit'
import {
  controlFor,
  ExpandedEditor,
  EXPANDS,
  InlineControl,
  stableJson,
  summarize,
  type ConfigKeyDef,
} from './fields'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Every operational constant this deployment can be told, rendered from
 * the served registry: nothing here names a key, so a key added in
 * api/config.py appears with no frontend change.
 *
 * The registry's own sections are the headings, a row is one line of fact
 * with the derivation behind a Hint, the tall editors open on demand, and a
 * value that differs from the seeded default says so and offers its way back.
 */

/** The order the sections read in: what a person can reach, then what
 *  the system does with it, then how it is watched. A section the API
 *  adds that is not named here sorts after these, alphabetically. */
const SECTION_ORDER = [
  'Access',
  'Boards',
  'Catalog',
  'Fetching',
  'Applications',
  'Health',
  'Extension',
]

/** Sentence one carries the fact; the rest is the derivation, and goes
 *  behind a Hint rather than into a paragraph per row. */
function splitHelp(help: string): [string, string | null] {
  const trimmed = help.trim()
  const match = /^([\s\S]+?[.!?])\s+(\S[\s\S]*)$/.exec(trimmed)
  return match ? [match[1], match[2]] : [trimmed, null]
}

function label(key: string): string {
  return humanize(key).replace(/\bai\b/gi, 'AI')
}

export default function ConfigPage() {
  const [registry, setRegistry] = useState<Record<string, ConfigKeyDef> | null>(
    null,
  )
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  const [search, setSearch] = useState('')
  // A link to one setting (/admin/config?q=weekly_spend_cap_usd, as the
  // setup checklist sends) opens the page searched for it.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get('q')
    if (q) setSearch(q)
  }, [])
  const [changedOnly, setChangedOnly] = useState(false)
  /** One editor open at a time: two tall editors at once is the wall of
   *  textareas this page was built to end. */
  const [open, setOpen] = useState<string | null>(null)
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [historyRevision, setHistoryRevision] = useState(0)

  useEffect(() => {
    fetch(`${BASE_PATH}/admin/api/config`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: { config?: Record<string, unknown>; keys?: unknown }) => {
        const keys = d.keys
        if (!keys || typeof keys !== 'object' || Array.isArray(keys)) {
          throw new Error('no registry')
        }
        const parsed: Record<string, ConfigKeyDef> = {}
        for (const [k, v] of Object.entries(keys)) {
          const def = v as Partial<ConfigKeyDef>
          if (typeof def?.type !== 'string') continue
          parsed[k] = {
            type: def.type,
            help: typeof def.help === 'string' ? def.help : '',
            choices: Array.isArray(def.choices)
              ? def.choices.filter((c): c is string => typeof c === 'string')
              : [],
            kind: typeof def.kind === 'string' ? def.kind : undefined,
            section:
              typeof def.section === 'string' && def.section.trim() !== ''
                ? def.section
                : undefined,
            // A key whose default is absent is a key this build cannot
            // call changed; it says nothing rather than guessing.
            default: 'default' in (def as object) ? def.default : undefined,
          }
        }
        setRegistry(parsed)
        setValues(d.config ?? {})
        setState('ok')
      })
      // NOT an empty registry: "no settings" is a claim about what this
      // deployment can be told, and a failed request must not make it.
      .catch(() => setState('error'))
  }, [])

  /** Optimistic, rolled back on refusal, with the API's own sentence
   *  shown verbatim: it is the only validator. */
  const valuesRef = useRef<Record<string, unknown>>({})
  valuesRef.current = values
  const save = useCallback((key: string, value: unknown): Promise<boolean> => {
    const rollback = valuesRef.current[key]
    setValues((prev) => ({ ...prev, [key]: value }))
    setBusyKey(key)
    return fetch(`${BASE_PATH}/admin/api/config`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ key, value }),
    })
      .then(async (r) => {
        if (!r.ok) {
          const d = (await r.json().catch(() => null)) as unknown
          throw new Error(
            errorMessage(d) ?? `the API answered ${r.status}; try again`,
          )
        }
        const saved = (await r.json()) as { key?: string; value?: unknown }
        if (saved.key === key && Object.hasOwn(saved, 'value'))
          setValues((prev) => ({ ...prev, [key]: saved.value }))
        toast.success('Saved.')
        setHistoryRevision((revision) => revision + 1)
        return true
      })
      .catch((e: Error) => {
        setValues((prev) => ({ ...prev, [key]: rollback }))
        toast.error(`not saved: ${e.message}`)
        return false
      })
      .finally(() => setBusyKey(null))
  }, [])

  const rows = useMemo(() => {
    const entries = Object.entries(registry ?? {}).map(([k, def]) => {
      const value = values[k]
      const control = controlFor(k, def, value)
      return {
        k,
        def,
        value,
        control,
        name: label(k),
        section: def.section ?? 'General',
        changed:
          def.default !== undefined &&
          stableJson(value) !== stableJson(def.default),
      }
    })
    entries.sort((a, b) => a.name.localeCompare(b.name))
    return entries
  }, [registry, values])

  const changedCount = rows.filter((r) => r.changed).length
  const q = search.trim().toLowerCase()
  const visible = rows.filter((r) => {
    if (changedOnly && !r.changed) return false
    if (!q) return true
    return `${r.k} ${r.name} ${r.section} ${r.def.help} ${stableJson(r.value)}`
      .toLowerCase()
      .includes(q)
  })

  const sections = useMemo(() => {
    const names = Array.from(new Set(visible.map((r) => r.section)))
    names.sort((a, b) => {
      const ai = SECTION_ORDER.indexOf(a)
      const bi = SECTION_ORDER.indexOf(b)
      if (ai !== -1 && bi !== -1) return ai - bi
      if (ai !== -1) return -1
      if (bi !== -1) return 1
      return a.localeCompare(b)
    })
    return names.map((name) => ({
      name,
      rows: visible.filter((r) => r.section === name),
    }))
  }, [visible])

  return (
    <div>
      <PageHeader
        title="Config"
        count={state === 'ok' ? rows.length : undefined}
        description={
          <>
            Everything this deployment can be told without a deploy.{' '}
            <Hint text="A change is written the moment you make it and takes effect on the next cycle; the API validates every value and refuses one in its own words.">
              how changes take effect
            </Hint>
          </>
        }
      />

      {state === 'error' && <LoadState state="error" noun="the settings" />}

      {state !== 'error' && (
        <Panel flush>
          <div className="px-4 pt-3">
            <TabRow
              tabs={[
                {
                  label: 'All',
                  count: state === 'loading' ? null : rows.length || undefined,
                  active: !changedOnly,
                  onClick: () => setChangedOnly(false),
                },
                {
                  label: 'Changed',
                  count: state === 'loading' ? null : changedCount,
                  active: changedOnly,
                  onClick: () => setChangedOnly(true),
                },
              ]}
            />
          </div>
          <Toolbar
            search={search}
            onSearch={setSearch}
            placeholder="Search settings, values and help…"
          />

          {/* Shaped like the loaded list: section bars over rows of a name
              line and a help line. */}
          {state === 'loading' &&
            Array.from({ length: 2 }).map((_, s) => (
              <div key={s}>
                <div className="border-b border-[var(--x-hair)] bg-[var(--x-wash)] px-4 py-2">
                  <Skeleton className="h-4 w-24" />
                </div>
                <ul className="divide-y divide-[var(--x-hair)]">
                  {Array.from({ length: 4 }).map((_, i) => (
                    <li key={i} className="px-4 py-3">
                      <Skeleton className="h-5 w-48" />
                      <Skeleton className="mt-1 h-[19px] w-2/3" />
                    </li>
                  ))}
                </ul>
              </div>
            ))}

          {state === 'ok' && visible.length === 0 && (
            <EmptyText>
              {changedOnly && !q
                ? 'Every setting is on its default.'
                : 'No setting matches this search.'}
            </EmptyText>
          )}

          {sections.map((section) => (
            <section key={section.name}>
              <div className="flex items-baseline gap-2 border-b border-[var(--x-hair)] bg-[var(--x-wash)] px-4 py-2">
                <SectionLabel>{section.name}</SectionLabel>
                <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
                  {section.rows.length}
                </span>
              </div>
              <ul className="divide-y divide-[var(--x-hair)]">
                {section.rows.map((row) => {
                  const [fact, rest] = splitHelp(row.def.help)
                  const expands = EXPANDS.has(row.control)
                  const isOpen = open === row.k
                  return (
                    <li key={row.k} className="px-4 py-3">
                      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
                        <div className="min-w-0 flex-1 basis-80">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm text-[var(--x-ink)]">
                              {row.name}
                            </span>
                            {row.changed && <Tag tone="accent">changed</Tag>}
                          </div>
                          <p className="mt-1 text-xs leading-relaxed text-[var(--x-slate)]">
                            {fact}
                            {rest && (
                              <>
                                {' '}
                                <Hint text={rest}>more</Hint>
                              </>
                            )}
                          </p>
                        </div>
                        <div className="flex max-w-full min-w-0 flex-wrap items-center justify-end gap-2">
                          {expands ? (
                            <>
                              <span className="text-xs text-[var(--x-ash)]">
                                {summarize(row.control, row.value)}
                              </span>
                              <Btn
                                size="sm"
                                variant={isOpen ? 'strong' : 'outline'}
                                onClick={() => setOpen(isOpen ? null : row.k)}
                              >
                                {isOpen ? 'Close' : 'Edit'}
                              </Btn>
                            </>
                          ) : (
                            <InlineControl
                              k={row.k}
                              def={row.def}
                              control={row.control}
                              value={row.value}
                              busy={busyKey === row.k}
                              onSave={(v) => save(row.k, v)}
                            />
                          )}
                          {row.changed && (
                            <ConfirmBtn
                              size="sm"
                              variant="ghost"
                              confirm="Reset?"
                              disabled={busyKey === row.k}
                              onConfirm={() => save(row.k, row.def.default)}
                            >
                              Reset
                            </ConfirmBtn>
                          )}
                        </div>
                      </div>
                      {isOpen && (
                        <div className="mt-3">
                          <ExpandedEditor
                            k={row.k}
                            def={row.def}
                            control={row.control}
                            value={row.value}
                            busy={busyKey === row.k}
                            onSave={(v) => save(row.k, v)}
                          />
                        </div>
                      )}
                    </li>
                  )
                })}
              </ul>
            </section>
          ))}
        </Panel>
      )}
      <ConfigHistory key={historyRevision} revision={historyRevision} />
    </div>
  )
}
