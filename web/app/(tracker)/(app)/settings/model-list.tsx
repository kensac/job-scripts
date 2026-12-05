import { cn } from '@/lib/utils'
import { describeBatch } from '@/lib/jobs/tracker/model-info'
import { Hint, labelType } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import type { ModelCatalog } from '@/lib/jobs/tracker/types'
import { PROVIDER_LABELS } from './providers'

/** Every model the catalog lists, by provider, with its price facts. */
export function ModelList({
  providerSections,
  activeModel,
  disabled,
  onPick,
}: {
  providerSections: ModelCatalog['providers']
  activeModel: string | null
  disabled: boolean
  onPick: (model: string) => void
}) {
  return (
    <>
      {providerSections.map((p) => (
        <div key={p.provider} className="mt-3">
          {providerSections.length > 1 && (
            <h3 className={cn('mb-2', labelType)}>
              {PROVIDER_LABELS[p.provider] ?? p.provider}
            </h3>
          )}
          <ul className="divide-y divide-[var(--x-hair)] border-y border-[var(--x-hair)]">
            {p.models.map((m) => {
              const active = activeModel === m.model
              const eligible = m.eligible !== false
              return (
                <li key={m.model}>
                  {/* An ineligible model stays VISIBLE, greyed, with
                            the API's reason as text: a silently missing
                            option reads as a bug and sends the reader
                            hunting for a model that "should" be there.
                            Absent `eligible` means eligible (older
                            deployments list only runnable models). */}
                  <button
                    type="button"
                    disabled={disabled || !eligible}
                    className={`flex w-full flex-wrap items-baseline gap-2.5 px-2 py-1.5 text-left text-sm transition-colors ${
                      active
                        ? 'bg-[var(--x-good-wash)]'
                        : eligible
                          ? 'hover:bg-[var(--x-wash)]'
                          : 'cursor-not-allowed opacity-60'
                    }`}
                    onClick={() => eligible && !active && onPick(m.model)}
                  >
                    <span className="shrink-0 font-mono text-xs text-[var(--x-ink)]">
                      {m.model}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-xs text-[var(--x-slate)]">
                      {m.note}
                    </span>
                    {/* Hint, not title: these two facts decide the
                              choice and must exist on a phone. */}
                    {m.structured_output === 'json_object' && (
                      <Hint
                        className="shrink-0 text-xs text-[var(--x-ash)]"
                        text="Guarantees valid JSON but cannot enforce a schema, so a reply can carry the wrong fields."
                      >
                        no schema
                      </Hint>
                    )}
                    <Hint
                      className="shrink-0 text-xs text-[var(--x-ash)]"
                      text={describeBatch(m).detail}
                    >
                      {describeBatch(m).label}
                    </Hint>
                    {/* The refusal, in the API's own words, as
                              visible text beside the greyed row - never
                              a tooltip. */}
                    {!eligible && (
                      <span className="shrink-0 text-xs text-[var(--x-ash)]">
                        {m.reason ?? 'not available on your key'}
                      </span>
                    )}
                    {active && (
                      <span className="shrink-0 text-xs text-[var(--x-good)]">
                        in use
                      </span>
                    )}
                  </button>
                  <div className="flex flex-wrap gap-x-3 gap-y-1 px-2 pb-2 text-xs text-[var(--x-slate)]">
                    {m.rate_in_per_mtok != null &&
                      m.rate_out_per_mtok != null && (
                        <span>
                          ${m.rate_in_per_mtok} input / ${m.rate_out_per_mtok}{' '}
                          output per 1M tokens (base rates)
                        </span>
                      )}
                    {m.rate_cached_in_per_mtok != null && (
                      <span>${m.rate_cached_in_per_mtok} cached input</span>
                    )}
                    {m.cache_write_5m_per_mtok != null && (
                      <span>
                        Cache writes: ${m.cache_write_5m_per_mtok} / 5m, $
                        {m.cache_write_1h_per_mtok} / 1h per 1M
                      </span>
                    )}
                    {m.context_tokens != null && (
                      <span>{fmtInt(m.context_tokens)} context</span>
                    )}
                    {m.max_output_tokens != null && (
                      <span>{fmtInt(m.max_output_tokens)} max output</span>
                    )}
                    {m.pricing_source_url && (
                      <a
                        className="underline underline-offset-2"
                        href={m.pricing_source_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Vendor pricing
                        {m.pricing_verified_on
                          ? ` · checked ${m.pricing_verified_on}`
                          : ''}
                      </a>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </>
  )
}
