import { Panel } from '../../ui/kit'
import type { AdminSpend } from '../../lib/api'
import { fmtInt, fmtPct, humanize } from '../../lib/format'

/**
 * One token class as a bar with its attributed subset shaded inside it
 * (cached inside input, reasoning inside output). Widths share the scale
 * passed as `max`, so the two bars are comparable; the subset is a darker
 * region of its parent, never a second addend.
 */
function TokenBar({
  label,
  total,
  subset,
  subsetLabel,
  max,
  tone,
}: {
  label: string
  total: number
  subset: number
  subsetLabel: string
  max: number
  tone: string
}) {
  const width = max > 0 ? (total / max) * 100 : 0
  const subsetWidth = total > 0 ? (subset / total) * 100 : 0
  return (
    <div className="flex items-center gap-3 text-xs">
      <span className="w-14 shrink-0 text-[var(--x-slate)]">{label}</span>
      <div className="h-3 flex-1">
        <div
          className="relative h-full overflow-hidden rounded-sm"
          style={{
            width: `${width}%`,
            backgroundColor: `color-mix(in oklab, ${tone} 30%, transparent)`,
          }}
        >
          <div
            className="absolute inset-y-0 left-0"
            style={{
              width: `${subsetWidth}%`,
              backgroundColor: tone,
            }}
          />
        </div>
      </div>
      <span className="shrink-0 text-right whitespace-nowrap text-[var(--x-slate)] tabular-nums">
        {fmtInt(total)} · {fmtPct(subset, total)} {subsetLabel}
      </span>
    </div>
  )
}

/**
 * The second cost lever: how much of the output is reasoning, overall and
 * per check type.
 */
export function ReasoningPanel({
  totals: t,
  byCheckType,
}: {
  totals: AdminSpend['totals']
  byCheckType: AdminSpend['by_check_type']
}) {
  const reasoningShare = fmtPct(t.reasoning_tokens, t.completion_tokens)
  return (
    <Panel>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[22px] font-light tracking-tight text-[var(--x-ink)] tabular-nums">
          {reasoningShare}
        </span>
        <span className="text-sm text-[var(--x-ink)]">
          of output tokens are reasoning
        </span>
      </div>
      {/* Composition, not addition: cached is a subset of input and
          reasoning a subset of output, so they render INSIDE their
          parent bars (a stacked sum would double count). Bars share one
          scale so input vs output reads at a glance. */}
      <div className="mt-3 space-y-2">
        <TokenBar
          label="Input"
          total={t.prompt_tokens}
          subset={t.cached_tokens}
          subsetLabel="cached"
          max={Math.max(t.prompt_tokens, t.completion_tokens)}
          tone="var(--x-series-1)"
        />
        <TokenBar
          label="Output"
          total={t.completion_tokens}
          subset={t.reasoning_tokens}
          subsetLabel="reasoning"
          max={Math.max(t.prompt_tokens, t.completion_tokens)}
          tone="var(--x-series-2)"
        />
      </div>
      <p className="mt-1 text-sm leading-relaxed text-[var(--x-slate)]">
        Output tokens dominate cost, and reasoning is most of the output, so
        reasoning effort is the biggest per-call cost lever there is.
      </p>
      {byCheckType.length > 0 && (
        <div className="mt-3 space-y-2">
          {byCheckType
            .filter((c) => c.completion_tokens > 0)
            .map((c) => {
              const share = (c.reasoning_tokens / c.completion_tokens) * 100
              return (
                <div
                  key={c.check_type}
                  className="flex items-center gap-3 text-xs"
                >
                  <span className="w-24 shrink-0 text-[var(--x-slate)]">
                    {humanize(c.check_type)}
                  </span>
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--x-wash)]">
                    <div
                      className="h-full rounded-full bg-[var(--x-series-1)]"
                      style={{ width: `${Math.min(100, share)}%` }}
                    />
                  </div>
                  <span className="w-12 shrink-0 text-right text-[var(--x-slate)] tabular-nums">
                    {share.toFixed(1)}%
                  </span>
                </div>
              )
            })}
        </div>
      )}
    </Panel>
  )
}
