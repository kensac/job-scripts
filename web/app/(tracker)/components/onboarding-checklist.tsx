'use client'

import { useEffect, useState } from 'react'
import { Check, Circle } from 'lucide-react'
import { toast } from 'sonner'
import { Btn, Panel, PanelHead, quietLink, SubLine } from '@/app/admin/ui/kit'
import {
  getJobOptions,
  getSettings,
  listFilters,
  listSources,
  putSettings,
} from '@/lib/jobs/tracker/client'
import {
  deriveOnboarding,
  type OnboardingStep,
} from '@/lib/jobs/tracker/onboarding'
import Link from 'next/link'

const DISMISS_KEY = 'onboarding:dismissed'
// The sponsorship answer is a fact of its own: bypass_sponsorship_filter
// defaults TRUE in the DB, so "I don't need sponsorship" and never-asked
// are the same stored value and declining must be recorded separately.
const SPONSORSHIP_ANSWERED_KEY = 'onboarding:sponsorship-answered'

/**
 * The board's getting-started checklist. A dismissible panel, not a
 * wizard and not a takeover: the board stays the page, and this floats
 * over its lower corner only while something is genuinely not set up.
 * It floats rather than sitting above the board because whether it shows
 * is known only after three fetches: in the flow it pushed the whole
 * fixed-height board down by its own height on every load that had it.
 *
 * Four steps and no others (#301); see lib/jobs/tracker/onboarding.ts.
 * State is derived there; the only writes are the dismissal and the
 * sponsorship answer, both kept in the settings prefs jsonb under
 * namespaced keys. Any fetch failing renders nothing: onboarding is a
 * convenience, and an error banner about a checklist would outrank the
 * board's own error surfaces for no user's benefit.
 */
export function OnboardingChecklist() {
  const [state, setState] = useState<{
    steps: OnboardingStep[]
    visible: boolean
  } | null>(null)
  const [prefs, setPrefs] = useState<Record<string, unknown>>({})

  useEffect(() => {
    Promise.all([
      listFilters(),
      // A boolean, answered by the light options endpoint (subscribed
      // names only) rather than the whole catalog; this runs on the board
      // page for every user who has not dismissed the checklist.
      getJobOptions()
        .then((o) => o.sources.length > 0)
        .catch(() =>
          listSources().then((sources) => sources.some((s) => s.enabled)),
        ),
      getSettings(),
    ])
      .then(([filters, hasEnabledSource, settings]) => {
        const p = (settings.prefs ?? {}) as Record<string, unknown>
        setPrefs(p)
        setState(
          deriveOnboarding({
            filterCount: filters.length,
            hasEnabledSource,
            sponsorshipAnswered: p[SPONSORSHIP_ANSWERED_KEY] === true,
            sponsorshipHidesFlagged:
              settings.bypass_sponsorship_filter === false,
            dismissed: p[DISMISS_KEY] === true,
            hasOwnKey: settings.has_byo_key === true,
          }),
        )
      })
      .catch(() => setState(null))
  }, [])

  /**
   * `needsIt` is the user's sentence ("I need visa sponsorship"); the
   * column is its inverse. bypass_sponsorship_filter TRUE means "show me
   * everything, including roles that state they do not sponsor"
   * (jobs.py:99), so needing sponsorship writes FALSE.
   */
  const answerSponsorship = (needsIt: boolean) => {
    const prevPrefs = prefs
    const nextPrefs = { ...prefs, [SPONSORSHIP_ANSWERED_KEY]: true }
    setPrefs(nextPrefs)
    setState((s) =>
      s
        ? {
            steps: s.steps.map((st) =>
              st.id === 'sponsorship' ? { ...st, done: true } : st,
            ),
            visible: s.steps.some((st) => st.id !== 'sponsorship' && !st.done),
          }
        : s,
    )
    // Same fresh-base merge as dismiss(): writing the mount-time prefs
    // snapshot would clobber board filters saved since.
    getSettings()
      .then((s) => {
        const fresh = (s.prefs ?? {}) as Record<string, unknown>
        return putSettings({
          bypass_sponsorship_filter: !needsIt,
          prefs: { ...fresh, [SPONSORSHIP_ANSWERED_KEY]: true },
        })
      })
      .catch(() => {
        // This write IS the filter. A swallowed failure would leave the
        // step closed and the person believing their board is filtered
        // while it is not, which is the one outcome this step exists to
        // prevent. Reopen and say so rather than wait for a reload.
        setPrefs(prevPrefs)
        setState((s) =>
          s
            ? {
                steps: s.steps.map((st) =>
                  st.id === 'sponsorship' ? { ...st, done: false } : st,
                ),
                visible: true,
              }
            : s,
        )
        toast.error('could not save that answer; your board is unchanged')
      })
  }

  const dismiss = () => {
    setState((s) => (s ? { ...s, visible: false } : s))
    // Merge over a FRESH read, not the mount-time snapshot: the prefs
    // jsonb is shared with the board's own writes (tracker_filters,
    // column layout), and a stale base here dropped the user's saved
    // board filters, not just this boolean. The narrow write-between-
    // read-and-write window remains; the mount-to-dismiss window, which
    // was the realistic one, does not.
    getSettings()
      .then((s) => {
        const fresh = (s.prefs ?? {}) as Record<string, unknown>
        return putSettings({ prefs: { ...fresh, [DISMISS_KEY]: true } })
      })
      .catch(() => {})
  }

  if (!state?.visible) return null

  return (
    <Panel className="fixed right-4 bottom-4 left-4 z-30 max-h-[60dvh] overflow-y-auto sm:left-auto sm:w-[24rem]">
      <PanelHead
        title="Getting set up"
        actions={
          <Btn variant="ghost" onClick={dismiss}>
            Don&rsquo;t show this again
          </Btn>
        }
      />
      <ul className="mt-2 space-y-2">
        {state.steps.map((step) => (
          <li key={step.id} className="flex items-start gap-2.5">
            {step.done ? (
              <Check
                className="mt-1 h-4 w-4 shrink-0 text-[var(--x-good)]"
                strokeWidth={1.5}
                aria-label="done"
              />
            ) : (
              <Circle
                className="mt-1 h-4 w-4 shrink-0 text-[var(--x-smoke)]"
                strokeWidth={1.5}
                aria-hidden
              />
            )}
            <span className="min-w-0">
              {step.done ? (
                <span className="text-sm text-[var(--x-ash)] line-through decoration-[var(--x-smoke)]">
                  {step.label}
                </span>
              ) : step.href ? (
                <Link href={step.href} className={`text-sm ${quietLink}`}>
                  {step.label}
                </Link>
              ) : (
                <span className="text-sm text-[var(--x-ink)]">
                  {step.label}
                </span>
              )}
              {!step.done && (
                <SubLine className="leading-relaxed">{step.hint}</SubLine>
              )}
              {!step.done && step.kind === 'choice' && (
                <span className="mt-2 flex flex-wrap gap-2">
                  <Btn
                    variant="outline"
                    onClick={() => answerSponsorship(true)}
                  >
                    I need sponsorship
                  </Btn>
                  <Btn variant="ghost" onClick={() => answerSponsorship(false)}>
                    I don&rsquo;t
                  </Btn>
                </span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
