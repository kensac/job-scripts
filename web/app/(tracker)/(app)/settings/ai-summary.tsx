import { Band, Metric } from '@/app/admin/ui/kit'
import { fmtInt, humanize } from '@/app/admin/lib/format'
import type {
  Grants,
  ModelCatalog,
  TrackerSettings,
} from '@/lib/jobs/tracker/types'
import { PROVIDER_LABELS } from './providers'

/** The account's AI position in four facts, before the controls that
 *  change it: what runs (not what was chosen), whose key, how much of
 *  the week's allowance is gone, and how many models are open. */
export function AiSummary({
  settings,
  grants,
  providerSections,
}: {
  settings: TrackerSettings
  grants: Grants | null
  providerSections: ModelCatalog['providers']
}) {
  const budget = grants?.weekly_token_budget ?? 0
  const spent = grants?.spent_this_week ?? 0
  const capped = budget > 0
  return (
    <Band>
      <Metric
        label="Runs on"
        value={settings.effective_model ?? 'nothing'}
        danger={!settings.effective_model}
        caption={runsOnCaption(settings)}
      />
      <Metric
        label="Whose key"
        value={
          grants?.key_source === 'byo'
            ? 'yours'
            : grants?.key_source === 'owner'
              ? 'shared'
              : 'none'
        }
        caption={
          grants?.key_source === 'byo'
            ? `${PROVIDER_LABELS[settings.ai_provider] ?? settings.ai_provider}, billed to you`
            : grants?.key_source === 'owner'
              ? 'the site owner pays'
              : 'add a key to turn AI filtering on'
        }
      />
      <Metric
        label="This week"
        value={
          capped
            ? `${Math.min(100, Math.round((spent / budget) * 100))}%`
            : grants
              ? fmtInt(spent)
              : ''
        }
        danger={capped && spent >= budget}
        caption={
          capped
            ? `${fmtInt(spent)} of ${fmtInt(budget)} tokens`
            : 'tokens used, no weekly limit'
        }
      />
      <Metric
        label="Models open to you"
        value={fmtInt(
          providerSections.reduce(
            (n, p) => n + p.models.filter((m) => m.eligible !== false).length,
            0,
          ),
        )}
        caption={`of ${fmtInt(providerSections.reduce((n, p) => n + p.models.length, 0))} the fleet knows`}
      />
    </Band>
  )
}

/** Why the model in use is the one it is, most urgent reason first. */
function runsOnCaption(settings: TrackerSettings): string {
  if (settings.unavailable_message) return settings.unavailable_message
  if (settings.unavailable_code || settings.unavailable_reason) {
    return humanize(
      settings.unavailable_code ?? settings.unavailable_reason ?? '',
    ).toLowerCase()
  }
  if (settings.substituted_from) {
    const reason = settings.substitution_reason
      ? `: ${settings.substitution_reason}`
      : ''
    return `instead of ${settings.substituted_from}${reason}`
  }
  return settings.ai_model ? 'the model you chose' : 'the provider default'
}
