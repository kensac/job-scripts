'use client'

import { useCallback, useEffect, useState } from 'react'
import { Save } from 'lucide-react'
import { humanize } from '@/app/admin/lib/format'
import {
  Btn,
  Input,
  MultiMenu,
  SectionLabel,
  SwitchRow,
} from '@/app/admin/ui/kit'

/**
 * The extension's feature controls (job-scripts #494): ONE atomic object,
 * validated whole. Omitted fields reset to defaults, so the editor loads
 * the whole stored value, edits a draft of it, and sends it whole; there
 * is no partial write. Three things are shown apart, as the contract
 * asks: the STORED controls (this editor), the EFFECTIVE availability the
 * public endpoint answers for an adapter (revision plus allowed/reason
 * per feature), and the DISABLED REASONS on that answer.
 */
export const EXTENSION_FEATURES = [
  'autofill',
  'ai_suggestions',
  'resume_upload',
  'auto_advance',
] as const
export type ExtensionFeature = (typeof EXTENSION_FEATURES)[number]

export interface ExtensionPolicy {
  features: Record<ExtensionFeature, boolean>
  disabled_adapters: string[]
  max_age_seconds: number
}

export const EXTENSION_POLICY_DEFAULTS: ExtensionPolicy = {
  features: {
    autofill: true,
    ai_suggestions: true,
    resume_upload: true,
    auto_advance: true,
  },
  disabled_adapters: [],
  max_age_seconds: 300,
}

/** The bundled readers' ids (reader.host), offered in the picker because
 *  the API validates syntax only and cannot catch a misspelled id. A typed
 *  id outside this list is accepted and marked. */
export const BUNDLED_READERS = [
  'ashby',
  'greenhouse',
  'lever',
  'adp',
  'adp2',
  'amazon',
  'apple',
  'avature',
  'bamboohr',
  'brassring',
  'breezyhr',
  'bytedance',
  'comeet',
  'cursor',
  'dayforcehcm',
  'dover',
  'eightfold',
  'freshteam',
  'google',
  'governmentjobs',
  'gusto',
  'ibm',
  'icims',
  'indeed',
  'jazzhr',
  'jobscore',
  'jobvite',
  'linkedin',
  'mechanize',
  'meta',
  'naukri',
  'netflix',
  'okta',
  'oraclecloud',
  'paylocity',
  'pinpointhq',
  'polymer',
  'recruitee',
  'rippling',
  'roblox',
  'seek',
  'smartrecruiters',
  'successfactors',
  'taleo',
  'talnet',
  'tesla',
  'tiktok',
  'trinethire',
  'uber',
  'ultipro',
  'waymo',
  'workable',
  'workday',
]

const FEATURE_HELP: Record<ExtensionFeature, string> = {
  autofill: 'Fill forms at all. Off stops every new automated fill.',
  ai_suggestions: 'Ask the model for an answer a form needs.',
  resume_upload: 'Attach the PDF to a form.',
  auto_advance: 'Press Continue for the person (and only if they opted in).',
}

/** The stored value as a whole policy, defaults filled for anything the
 *  read did not carry (the API serves it whole; this is belt and braces). */
export function normalizeExtensionPolicy(value: unknown): ExtensionPolicy {
  const v = (value ?? {}) as Partial<ExtensionPolicy>
  const f = (v.features ?? {}) as Partial<Record<ExtensionFeature, unknown>>
  const features = { ...EXTENSION_POLICY_DEFAULTS.features }
  for (const k of EXTENSION_FEATURES) {
    if (typeof f[k] === 'boolean') features[k] = f[k] as boolean
  }
  return {
    features,
    disabled_adapters: Array.isArray(v.disabled_adapters)
      ? v.disabled_adapters.filter((x): x is string => typeof x === 'string')
      : [],
    max_age_seconds:
      typeof v.max_age_seconds === 'number' &&
      Number.isFinite(v.max_age_seconds)
        ? v.max_age_seconds
        : EXTENSION_POLICY_DEFAULTS.max_age_seconds,
  }
}

interface Effective {
  status: number
  body: {
    revision?: string
    max_age_seconds?: number
    features?: Partial<
      Record<ExtensionFeature, { allowed: boolean; reason: string | null }>
    >
  } | null
}

export function ExtensionPolicyField({
  value,
  busy,
  onSave,
}: {
  value: unknown
  busy: boolean
  onSave: (value: unknown) => void
}) {
  const stored = normalizeExtensionPolicy(value)
  const [draft, setDraft] = useState<ExtensionPolicy>(stored)
  const [storedKey, setStoredKey] = useState(JSON.stringify(stored))
  const [custom, setCustom] = useState('')
  const [maxAgeText, setMaxAgeText] = useState(String(stored.max_age_seconds))
  // A fresh read replaces the draft: the value is whole, and an edit
  // in another tab (last write wins) must not be painted over here.
  const key = JSON.stringify(stored)
  if (key !== storedKey) {
    setStoredKey(key)
    setDraft(stored)
    setMaxAgeText(String(stored.max_age_seconds))
  }
  const dirty = JSON.stringify(draft) !== storedKey

  // Effective availability, per adapter, from the PUBLIC endpoint the
  // extension itself reads: what the stored controls come to for that
  // reader, with the reason when a feature is off. 404 means the API in
  // front of the proxy predates the endpoint; nothing is claimed then.
  const [effective, setEffective] = useState<Record<string, Effective>>({})
  const [effectiveTick, setEffectiveTick] = useState(0)
  const probeAdapters = Array.from(
    new Set(['greenhouse', ...stored.disabled_adapters]),
  ).slice(0, 8)
  const probeKey = probeAdapters.join(',')
  useEffect(() => {
    let cancelled = false
    Promise.all(
      probeKey.split(',').map(async (adapter) => {
        try {
          const r = await fetch(
            `/api/extension/config?schema_version=1&adapter=${encodeURIComponent(adapter)}`,
            { cache: 'no-store' },
          )
          const body = (await r.json().catch(() => null)) as Effective['body']
          return [adapter, { status: r.status, body }] as const
        } catch {
          return [adapter, { status: 0, body: null }] as const
        }
      }),
    ).then((pairs) => {
      if (!cancelled) setEffective(Object.fromEntries(pairs))
    })
    return () => {
      cancelled = true
    }
  }, [probeKey, effectiveTick, storedKey])

  const save = useCallback(() => {
    const n = Number(maxAgeText.trim())
    if (!Number.isInteger(n) || n < 0 || n > 86400) return
    // Whole object, every time: a partial write resets what it omits.
    onSave({
      features: { ...draft.features },
      disabled_adapters: [...draft.disabled_adapters],
      max_age_seconds: n,
    })
    setEffectiveTick((t) => t + 1)
  }, [draft, maxAgeText, onSave])

  const maxAgeNumber = Number(maxAgeText.trim())
  const maxAgeOk =
    Number.isInteger(maxAgeNumber) && maxAgeNumber >= 0 && maxAgeNumber <= 86400
  const notBundled = draft.disabled_adapters.filter(
    (a) => !BUNDLED_READERS.includes(a),
  )
  const anyEffective = Object.values(effective).some((e) => e.status === 200)
  const effective404 =
    Object.keys(effective).length > 0 &&
    Object.values(effective).every((e) => e.status === 404)

  return (
    <div className="space-y-3">
      {/* STORED controls */}
      <div>
        <SectionLabel>Stored controls</SectionLabel>
        <ul className="mt-1 space-y-1.5">
          {EXTENSION_FEATURES.map((f) => (
            <li key={f}>
              <SwitchRow
                checked={draft.features[f]}
                disabled={busy}
                onChange={(on) =>
                  setDraft((d) => ({
                    ...d,
                    features: { ...d.features, [f]: on },
                  }))
                }
                label={humanize(f)}
                description={FEATURE_HELP[f]}
              />
            </li>
          ))}
        </ul>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-xs text-[var(--x-ink)]">Disabled readers</span>
          <MultiMenu
            values={draft.disabled_adapters.filter((a) =>
              BUNDLED_READERS.includes(a),
            )}
            onChange={(next) =>
              setDraft((d) => ({
                ...d,
                disabled_adapters: [
                  ...next,
                  ...d.disabled_adapters.filter(
                    (a) => !BUNDLED_READERS.includes(a),
                  ),
                ],
              }))
            }
            placeholder="none"
            label="Bundled readers to disable"
            options={BUNDLED_READERS.map((id) => ({ value: id, label: id }))}
          />
          <Input
            aria-label="Disable a reader by id"
            className="w-40 text-xs"
            placeholder="other reader id…"
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== 'Enter') return
              const id = custom.trim().toLowerCase()
              if (!id || draft.disabled_adapters.includes(id)) return
              setDraft((d) => ({
                ...d,
                disabled_adapters: [...d.disabled_adapters, id],
              }))
              setCustom('')
            }}
          />
        </div>
        {draft.disabled_adapters.length > 0 && (
          <span className="mt-1 flex flex-wrap gap-1.5">
            {draft.disabled_adapters.map((a) => (
              <span
                key={a}
                className={`inline-flex items-center gap-1 rounded border px-1.5 py-px font-mono text-[11px] ${
                  BUNDLED_READERS.includes(a)
                    ? 'border-[var(--x-hair)] text-[var(--x-ink)]'
                    : 'border-[var(--x-warn-line)] text-[var(--x-warn)]'
                }`}
                title={
                  BUNDLED_READERS.includes(a)
                    ? 'a bundled reader'
                    : 'not a bundled reader: the API accepts any id, so check the spelling'
                }
              >
                {a}
                {!BUNDLED_READERS.includes(a) ? ' (not bundled)' : ''}
                <button
                  type="button"
                  aria-label={`Re-enable ${a}`}
                  className="text-[var(--x-ash)] hover:text-[var(--x-danger)]"
                  disabled={busy}
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      disabled_adapters: d.disabled_adapters.filter(
                        (x) => x !== a,
                      ),
                    }))
                  }
                >
                  ×
                </button>
              </span>
            ))}
          </span>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-[var(--x-ink)]">Cache for</span>
          <Input
            aria-label="Max age seconds"
            inputMode="numeric"
            className="w-24 text-right text-xs tabular-nums"
            value={maxAgeText}
            onChange={(e) => setMaxAgeText(e.target.value)}
          />
          <span className="text-[var(--x-ash)]">
            seconds (0 to 86,400; 0 means the fresh answer only, nothing reused
            offline)
          </span>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Btn
            variant="outline"
            disabled={
              busy ||
              !maxAgeOk ||
              (!dirty && maxAgeNumber === stored.max_age_seconds)
            }
            onClick={save}
          >
            <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> Save whole policy
          </Btn>
          <Btn
            variant="ghost"
            disabled={busy}
            title="Set every control back to its default; nothing is saved until you press Save"
            onClick={() => {
              setDraft(EXTENSION_POLICY_DEFAULTS)
              setMaxAgeText(String(EXTENSION_POLICY_DEFAULTS.max_age_seconds))
            }}
          >
            Reset draft to defaults
          </Btn>
          <span className="text-[11px] text-[var(--x-ash)]">
            saved whole; last write wins
            {notBundled.length > 0
              ? ` · ${notBundled.length} id${notBundled.length === 1 ? '' : 's'} not bundled`
              : ''}
          </span>
        </div>
      </div>

      {/* EFFECTIVE availability and DISABLED REASONS, from the public endpoint */}
      <div>
        <SectionLabel>Effective, as the extension reads it</SectionLabel>
        {effective404 && (
          <p className="mt-1 text-xs text-[var(--x-ash)]">
            The API in front of this page does not serve the extension endpoint
            yet; what the extension will read is not known here.
          </p>
        )}
        {!effective404 &&
          !anyEffective &&
          Object.keys(effective).length > 0 && (
            <p className="mt-1 text-xs text-[var(--x-danger)]">
              The public endpoint did not answer with controls (
              {Object.values(effective)
                .map((e) => e.status)
                .join(', ')}
              ): 409 is an unsupported schema, 503 a stored policy that fails
              validation, 0 no answer.
            </p>
          )}
        {anyEffective && (
          <ul className="mt-1 space-y-1 text-xs">
            {probeAdapters.map((adapter) => {
              const e = effective[adapter]
              if (!e || e.status !== 200 || !e.body) return null
              const rev = e.body.revision ?? ''
              return (
                <li key={adapter} className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[var(--x-ink)]">
                    {adapter}
                  </span>
                  {EXTENSION_FEATURES.map((f) => {
                    const fe = e.body?.features?.[f]
                    return (
                      <span
                        key={f}
                        className={`rounded border px-1.5 py-px text-[11px] ${
                          fe?.allowed
                            ? 'border-[var(--x-hair)] text-[var(--x-slate)]'
                            : 'border-[var(--x-warn-line)] text-[var(--x-warn)]'
                        }`}
                        title={
                          fe
                            ? fe.allowed
                              ? 'allowed'
                              : `off: ${fe.reason ?? 'no reason given'}`
                            : 'not in the answer'
                        }
                      >
                        {humanize(f)}
                        {fe && !fe.allowed
                          ? ` off (${(fe.reason ?? 'no reason').toLowerCase().replace(/_/g, ' ')})`
                          : ''}
                      </span>
                    )
                  })}
                  <span
                    className="font-mono text-[11px] text-[var(--x-ash)]"
                    title="the policy's identity (a hash, not a counter)"
                  >
                    rev {rev.slice(0, 12) || '?'}
                  </span>
                  {typeof e.body.max_age_seconds === 'number' && (
                    <span className="text-[11px] text-[var(--x-ash)]">
                      cached {e.body.max_age_seconds}s
                    </span>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </div>
  )
}
