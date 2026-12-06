'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslations } from 'next-intl'
import { toast } from 'sonner'
import { errorMessage } from '@/app/admin/lib/format'
import { BASE_PATH } from '@/lib/base-path'
import { ConfigHistory } from '../components/config-history'
import {
  Btn,
  ConfirmBtn,
  EmptyText,
  Hint,
  LoadState,
  PageHeader,
  Panel,
  SectionLabel,
  Skeleton,
  SwitchRow,
  TabRow,
  Tag,
  Toolbar,
} from '../ui/kit'
import {
  controlFor,
  ExpandedEditor,
  EXPANDS,
  InlineControl,
  parseKey,
  splitHelp,
  stableJson,
  Summary,
  type ConfigKeyDef,
} from './fields'

/**
 * Every setting this instance can be told, rendered from the served
 * registry: nothing here names a key, so a key added in
 * api/config_keys/ appears with no frontend change, under the label, unit,
 * bounds, section, group and tier the registry gives it.
 *
 * The handful of basic settings show first; the advanced ones wait behind
 * a remembered switch, and a search or the Changed view reaches every key
 * whatever its tier. A row is one line of fact with the derivation behind
 * a Hint; a value saves from its own row and a refusal is said under it,
 * with what was typed kept.
 */

/** The order the sections read in: what a person can reach, what the
 *  instance spends and does, then how it is watched. A section the API
 *  adds that is not named here sorts after these, alphabetically. */
const SECTION_ORDER = [
  'Instance',
  'Access',
  'Fleet',
  'Boards',
  'Catalog',
  'Fetching',
  'Mail',
  'Applications',
  'Embeddings',
  'Extension',
  'Health',
]

const ADVANCED_KEY = 'job-scripts:config-advanced'

function sectionId(name: string): string {
  return `config-${name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
}

/** The API's refusal names the key before its reason; under the key's own
 *  row the name is already there. */
function reason(key: string, message: string): string {
  return message.startsWith(`${key}: `)
    ? message.slice(key.length + 2)
    : message
}

export default function ConfigPage() {
  const t = useTranslations('Config')
  const [registry, setRegistry] = useState<Array<
    [string, ConfigKeyDef]
  > | null>(null)
  const [values, setValues] = useState<Record<string, unknown>>({})
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  const [search, setSearch] = useState('')
  const [changedOnly, setChangedOnly] = useState(false)
  const [advanced, setAdvanced] = useState(false)
  /** One editor open at a time: two tall editors at once is a wall of
   *  textareas. */
  const [open, setOpen] = useState<string | null>(null)
  const [busyKey, setBusyKey] = useState<string | null>(null)
  /** What is wrong with a key's last write or draft, said under its row. */
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [historyRevision, setHistoryRevision] = useState(0)

  // A link to one setting (/admin/config?q=weekly_spend_cap_usd, as the
  // setup checklist sends) opens the page searched for it, and the
  // advanced switch is the viewer's own, kept between visits.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get('q')
    if (q) setSearch(q)
    try {
      setAdvanced(window.localStorage.getItem(ADVANCED_KEY) === '1')
    } catch {}
  }, [])
  const showAdvanced = (on: boolean) => {
    setAdvanced(on)
    try {
      window.localStorage.setItem(ADVANCED_KEY, on ? '1' : '0')
    } catch {}
  }
  // The search stays in the address, so a searched page can be linked.
  const onSearch = (q: string) => {
    setSearch(q)
    const url = new URL(window.location.href)
    if (q.trim()) url.searchParams.set('q', q)
    else url.searchParams.delete('q')
    window.history.replaceState(window.history.state, '', url)
  }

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
        const parsed: Array<[string, ConfigKeyDef]> = []
        for (const [k, v] of Object.entries(keys)) {
          const def = parseKey(k, v)
          if (def) parsed.push([k, def])
        }
        setRegistry(parsed)
        setValues(d.config ?? {})
        setState('ok')
      })
      // NOT an empty registry: "no settings" is a claim about what this
      // instance can be told, and a failed request must not make it.
      .catch(() => setState('error'))
  }, [])

  const report = useCallback((key: string, problem: string | null) => {
    setErrors((prev) => {
      if (problem === null) {
        if (!(key in prev)) return prev
        const next = { ...prev }
        delete next[key]
        return next
      }
      return { ...prev, [key]: problem }
    })
  }, [])

  /** Optimistic, rolled back on refusal, with the API's own sentence put
   *  under the field: the API is the only validator that counts. */
  const valuesRef = useRef<Record<string, unknown>>({})
  valuesRef.current = values
  const save = useCallback(
    (key: string, label: string, value: unknown): Promise<boolean> => {
      const rollback = valuesRef.current[key]
      setValues((prev) => ({ ...prev, [key]: value }))
      setBusyKey(key)
      report(key, null)
      return fetch(`${BASE_PATH}/admin/api/config`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ key, value }),
      })
        .then(async (r) => {
          if (!r.ok) {
            const d = (await r.json().catch(() => null)) as unknown
            throw new Error(
              errorMessage(d) ?? t('refusedStatus', { status: r.status }),
            )
          }
          const saved = (await r.json()) as { key?: string; value?: unknown }
          if (saved.key === key && Object.hasOwn(saved, 'value'))
            setValues((prev) => ({ ...prev, [key]: saved.value }))
          toast.success(t('saved', { label }))
          setHistoryRevision((revision) => revision + 1)
          return true
        })
        .catch((e: Error) => {
          setValues((prev) => ({ ...prev, [key]: rollback }))
          report(key, reason(key, e.message))
          return false
        })
        .finally(() => setBusyKey(null))
    },
    [report, t],
  )

  const rows = useMemo(
    () =>
      (registry ?? []).map(([k, def], order) => {
        const value = values[k]
        return {
          k,
          def,
          order,
          value,
          control: controlFor(def),
          section: def.section ?? 'General',
          changed:
            def.default !== undefined &&
            stableJson(value) !== stableJson(def.default),
        }
      }),
    [registry, values],
  )

  const q = search.trim().toLowerCase()
  // A search or the Changed view is a question about every key; only the
  // plain list is narrowed to the basic ones.
  const narrowed = !q && !changedOnly && !advanced
  const changedCount = rows.filter((r) => r.changed).length
  const advancedCount = rows.filter((r) => r.def.tier === 'advanced').length
  const visible = rows.filter((r) => {
    if (changedOnly && !r.changed) return false
    if (narrowed && r.def.tier === 'advanced') return false
    if (!q) return true
    return `${r.k} ${r.def.label} ${r.section} ${r.def.group ?? ''} ${r.def.help}`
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
    return names.map((name) => {
      const inSection = visible.filter((r) => r.section === name)
      // Groups in the order the registry first names them, the keys with
      // no group first; within a group, the registry's own order.
      const groups: Array<{ name: string | null; rows: typeof inSection }> = []
      for (const row of inSection) {
        const group = row.def.group ?? null
        let bucket = groups.find((g) => g.name === group)
        if (!bucket) {
          bucket = { name: group, rows: [] }
          if (group === null) groups.unshift(bucket)
          else groups.push(bucket)
        }
        bucket.rows.push(row)
      }
      return { name, count: inSection.length, groups }
    })
  }, [visible])

  const hiddenCount = narrowed ? advancedCount : 0

  return (
    <div>
      <PageHeader
        title={t('title')}
        count={state === 'ok' ? rows.length : undefined}
        description={
          <>
            {t('description')} <Hint text={t('howHint')}>{t('how')}</Hint>
          </>
        }
      />

      {state === 'error' && <LoadState state="error" noun={t('noun')} />}

      {state !== 'error' && (
        <div className="lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:items-start lg:gap-6">
          {/* One nav for every width: a row of chips that scrolls sideways
              above the list on a phone, a column beside it from lg up.
              Under md it sticks below the shell's own phone strip, which is
              sticky at the top and 53px tall. */}
          <nav
            aria-label={t('sections')}
            className="sticky top-[53px] z-10 -mx-1 mb-3 flex gap-1.5 overflow-x-auto bg-[var(--x-canvas)] px-1 py-2 md:top-0 lg:top-4 lg:mx-0 lg:mb-0 lg:flex-col lg:gap-0.5 lg:overflow-visible lg:bg-transparent lg:p-0"
          >
            {state === 'loading' &&
              Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-7 w-20 shrink-0 lg:w-32" />
              ))}
            {sections.map((section) => (
              <a
                key={section.name}
                href={`#${sectionId(section.name)}`}
                className="flex shrink-0 items-center justify-between gap-2 rounded border border-[var(--x-hair)] px-2.5 py-1 text-xs text-[var(--x-slate)] hover:border-[var(--x-rule)] hover:text-[var(--x-ink)] lg:border-transparent lg:px-2 lg:py-1.5 lg:text-sm lg:hover:bg-[var(--x-wash)]"
              >
                {section.name}
                <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
                  {section.count}
                </span>
              </a>
            ))}
          </nav>

          <div className="min-w-0">
            <Panel flush>
              <div className="px-4 pt-3">
                <TabRow
                  tabs={[
                    {
                      label: t('all'),
                      count:
                        state === 'loading' ? null : rows.length || undefined,
                      active: !changedOnly,
                      onClick: () => setChangedOnly(false),
                    },
                    {
                      label: t('changed'),
                      count: state === 'loading' ? null : changedCount,
                      active: changedOnly,
                      onClick: () => setChangedOnly(true),
                    },
                  ]}
                />
              </div>
              <Toolbar
                search={search}
                onSearch={onSearch}
                placeholder={t('search')}
              >
                <SwitchRow
                  checked={advanced}
                  onChange={showAdvanced}
                  label={t('showAdvanced', { count: advancedCount })}
                  className="text-xs"
                />
              </Toolbar>

              {/* Shaped like the loaded list: section bars over rows of a
                  name line and a help line. */}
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
                  {changedOnly && !q ? t('allDefault') : t('noMatch')}
                </EmptyText>
              )}

              {sections.map((section) => (
                <section
                  key={section.name}
                  id={sectionId(section.name)}
                  aria-label={section.name}
                  className="scroll-mt-28 md:scroll-mt-14 lg:scroll-mt-4"
                >
                  <div className="flex items-baseline gap-2 border-b border-[var(--x-hair)] bg-[var(--x-wash)] px-4 py-2">
                    <SectionLabel>{section.name}</SectionLabel>
                    <span className="text-[11px] text-[var(--x-ash)] tabular-nums">
                      {section.count}
                    </span>
                  </div>
                  {section.groups.map((group) => (
                    <div key={group.name ?? ''}>
                      {group.name && (
                        <h3 className="px-4 pt-3 text-xs font-medium text-[var(--x-slate)]">
                          {group.name}
                        </h3>
                      )}
                      <ul className="divide-y divide-[var(--x-hair)]">
                        {group.rows.map((row) => (
                          <ConfigRow
                            key={row.k}
                            row={row}
                            isOpen={open === row.k}
                            busy={busyKey === row.k}
                            error={errors[row.k]}
                            onToggle={() =>
                              setOpen(open === row.k ? null : row.k)
                            }
                            onSave={(v) => save(row.k, row.def.label, v)}
                            report={(p) => report(row.k, p)}
                          />
                        ))}
                      </ul>
                    </div>
                  ))}
                </section>
              ))}

              {state === 'ok' && hiddenCount > 0 && (
                <div className="flex flex-wrap items-center gap-2 border-t border-[var(--x-hair)] px-4 py-3 text-xs text-[var(--x-slate)]">
                  {t('advancedHidden', { count: hiddenCount })}
                  <Btn size="sm" onClick={() => showAdvanced(true)}>
                    {t('showAdvancedShort')}
                  </Btn>
                </div>
              )}
            </Panel>
            <ConfigHistory key={historyRevision} revision={historyRevision} />
          </div>
        </div>
      )}
    </div>
  )
}

function ConfigRow({
  row,
  isOpen,
  busy,
  error,
  onToggle,
  onSave,
  report,
}: {
  row: {
    k: string
    def: ConfigKeyDef
    value: unknown
    control: ReturnType<typeof controlFor>
    changed: boolean
  }
  isOpen: boolean
  busy: boolean
  error: string | undefined
  onToggle: () => void
  onSave: (value: unknown) => Promise<boolean>
  report: (problem: string | null) => void
}) {
  const t = useTranslations('Config')
  const [fact, rest] = splitHelp(row.def.help)
  const expands = EXPANDS.has(row.control)
  const id = `config-field-${row.k}`
  const errorId = error ? `${id}-error` : undefined
  const field = {
    id,
    label: row.def.label,
    def: row.def,
    value: row.value,
    busy,
    errorId,
    onSave,
    report,
  }
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1 basis-72">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm text-[var(--x-ink)]">{row.def.label}</span>
            {row.changed && <Tag tone="accent">{t('changedTag')}</Tag>}
            {row.def.tier === 'advanced' && <Tag>{t('advancedTag')}</Tag>}
            <code className="font-mono text-[11px] break-all text-[var(--x-ash)]">
              {row.k}
            </code>
          </div>
          <p className="mt-1 text-xs leading-relaxed text-[var(--x-slate)]">
            {fact}
            {rest && (
              <>
                {' '}
                <Hint text={rest}>{t('more')}</Hint>
              </>
            )}
          </p>
        </div>
        <div className="flex max-w-full min-w-0 flex-wrap items-center justify-end gap-2">
          {expands ? (
            <>
              <span className="text-xs text-[var(--x-ash)]">
                <Summary control={row.control} value={row.value} />
              </span>
              <Btn
                size="sm"
                variant={isOpen ? 'strong' : 'outline'}
                aria-expanded={isOpen}
                aria-controls={`${id}-editor`}
                onClick={onToggle}
              >
                {isOpen ? t('close') : t('edit')}
              </Btn>
            </>
          ) : (
            <InlineControl {...field} control={row.control} />
          )}
          {row.changed && (
            <ConfirmBtn
              size="sm"
              variant="ghost"
              confirm={t('resetConfirm')}
              disabled={busy}
              onConfirm={() => void onSave(row.def.default)}
            >
              {t('reset')}
            </ConfirmBtn>
          )}
        </div>
      </div>
      {error && (
        <p
          id={errorId}
          role="alert"
          className="mt-2 text-xs text-[var(--x-danger)]"
        >
          {t('notSaved', { reason: error })}
        </p>
      )}
      {expands && isOpen && (
        <div className="mt-3" id={`${id}-editor`}>
          <ExpandedEditor {...field} control={row.control} />
        </div>
      )}
    </li>
  )
}
