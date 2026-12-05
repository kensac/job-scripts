import { Input, Menu } from '@/app/admin/ui/kit'
import { modelEfforts } from '@/lib/jobs/tracker/model-info'

/** One-line explanations for every knob, per the no-jargon rule. */
const PARAM_COPY: Record<string, { label: string; hint: string }> = {
  reasoning_effort: {
    label: 'Reasoning effort',
    hint: 'How long the model thinks before answering. Higher is smarter and slower.',
  },
  effort: {
    label: 'Effort',
    hint: 'How hard Claude works per posting. Higher is smarter and costs more.',
  },
  temperature: {
    label: 'Temperature',
    hint: '0 is strict and repeatable; higher gets more creative. Filtering likes 0.',
  },
  max_output_tokens: {
    label: 'Max output tokens',
    hint: 'Cap on the length of each AI answer. The default is fine.',
  },
}

/** Fallback only: the models endpoint serves `reasoning_accepts` per
 *  model, and the active model's list is what the menu offers. */
const EFFORT_VALUES: Record<string, string[]> = {
  reasoning_effort: ['minimal', 'low', 'medium', 'high'],
  effort: ['low', 'medium', 'high', 'xhigh', 'max'],
}

/** The tuning knobs the active model's provider accepts. */
export function ModelParams({
  params,
  reasoningAccepts,
  values,
  resetKey,
  onSave,
}: {
  params: string[]
  reasoningAccepts: string[] | undefined
  values: Record<string, unknown> | null | undefined
  resetKey: number
  onSave: (key: string, value: string) => void
}) {
  // The values a reasoning knob accepts are per MODEL (xAI takes it on
  // some models and refuses it on others), so the active model's own
  // datasheet drives the menu; the constant only covers an older API.
  const effortValues = (param: string): string[] | undefined => {
    return EFFORT_VALUES[param]
      ? modelEfforts(reasoningAccepts, EFFORT_VALUES[param])
      : undefined
  }

  return (
    <div className="mt-4 space-y-3 border-t border-[var(--x-hair)] pt-3">
      {params.map((param) => {
        if (EFFORT_VALUES[param] && effortValues(param)?.length === 0)
          return null
        const copy = PARAM_COPY[param]
        const current = String(values?.[param] ?? '')
        return (
          <div key={param} className="flex flex-wrap items-center gap-2">
            <span className="w-36 text-sm text-[var(--x-ink)]">
              {copy?.label ?? param}
            </span>
            {effortValues(param) ? (
              <Menu
                value={current || null}
                onChange={(v) => onSave(param, v ?? '')}
                placeholder="default"
                label={copy?.label ?? param}
                options={effortValues(param)!.map((v) => ({
                  value: v,
                  label: v,
                }))}
              />
            ) : (
              <Input
                aria-label={copy?.label ?? param}
                inputMode="numeric"
                placeholder="default"
                className="w-28 tabular-nums"
                // Keyed so a reload (or a refused save's reset)
                // remounts the field to the account's real
                // value; a plain defaultValue kept the refused
                // number in the DOM forever.
                key={`${param}:${current}:${resetKey}`}
                defaultValue={current}
                onBlur={(e) => onSave(param, e.target.value.trim())}
              />
            )}
            <span className="text-xs text-[var(--x-ash)]">{copy?.hint}</span>
          </div>
        )
      })}
    </div>
  )
}
