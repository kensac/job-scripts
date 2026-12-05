'use client'

import {
  useCallback,
  useEffect,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react'
import { toast } from 'sonner'
import { ConfirmBtn, DrawerSection, Menu } from '@/app/admin/ui/kit'
import { DecisionPath } from '@/app/admin/components/decision-path'
import { explainCheck } from '@/lib/jobs/tracker/client'
import { BASE_PATH } from '@/lib/base-path'

// The manual re-check endpoint is admin-only; probe once so the buttons
// only render for accounts that can actually use them. Only a DEFINITIVE
// answer is cached: 2xx (admin) or 401/403 (not admin). A network blip or
// a 500 re-probes on the next drawer open; caching `false` for it would
// remove every admin control for the session with nothing saying why.
let adminProbe: Promise<boolean> | null = null
function probeAdmin(): Promise<boolean> {
  adminProbe ??= fetch(`${BASE_PATH}/admin/api/options`, { cache: 'no-store' })
    .then((r) => {
      if (r.ok) return true
      if (r.status === 401 || r.status === 403) return false
      adminProbe = null
      return false
    })
    .catch(() => {
      adminProbe = null
      return false
    })
  return adminProbe
}

/** Every reason this posting is, or is not, on the board, with the
 *  per-verdict "Why?" and the admin Re-check. Mounted per job, so the
 *  explanations below never outlive the job they were asked about. */
export function DecisionPathSection({
  jobId,
  onClosedVerdict,
  modelChoice,
  setModelChoice,
}: {
  jobId: number
  onClosedVerdict: (verdict: 'open' | 'closed') => void
  /** Session-local selections, layered over the served defaults. Held by
   *  the drawer so they survive switching jobs: the server remembers
   *  defaults per check OPTION, not per job, and the picker mirrors that. */
  modelChoice: Record<string, string>
  setModelChoice: Dispatch<SetStateAction<Record<string, string>>>
}) {
  // Manual re-checks are admin-only; the decision path carries the filter ids.
  const [isAdmin, setIsAdmin] = useState(false)
  const [rechecking, setRechecking] = useState<string | null>(null)
  // The re-check model picker (#324): what this admin may run, and the
  // remembered default per check option. Empty models = the options
  // endpoint is not deployed, and no picker renders; the run then omits
  // `model` and the server's own default applies.
  const [checkModels, setCheckModels] = useState<string[]>([])
  const [checkDefaults, setCheckDefaults] = useState<Record<string, string>>({})
  const chosenModel = useCallback(
    (option: string): string | undefined =>
      modelChoice[option] ?? checkDefaults[option] ?? checkModels[0],
    [modelChoice, checkDefaults, checkModels],
  )
  // On-demand explanations. Routine verdicts are recorded with lean schemas
  // that omit reasons to save output tokens, so most rows arrive with nothing
  // to read; this fills them in per row, keyed by the same label the buttons
  // use. Any user can ask, it spends their own budget, not an admin's.
  const [explaining, setExplaining] = useState<string | null>(null)
  const [reasons, setReasons] = useState<Record<string, string>>({})
  // A re-check records a new verdict; the path reads it again.
  const [pathRevision, setPathRevision] = useState(0)
  useEffect(() => {
    // Runs per open job, not once per board load: the drawer itself mounts
    // for every visitor whether or not it ever opens, and a transient probe
    // failure must re-probe on the next open. The module-level promise
    // still caches a success across opens.
    probeAdmin().then((ok) => {
      setIsAdmin(ok)
      if (!ok) return
      fetch(`${BASE_PATH}/admin/api/checks/options`, { cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((d: { models?: string[]; defaults?: Record<string, string> }) => {
          setCheckModels(Array.isArray(d.models) ? d.models : [])
          setCheckDefaults(
            d.defaults && typeof d.defaults === 'object' ? d.defaults : {},
          )
        })
        .catch(() => {})
    })
  }, [jobId])

  const explain = useCallback(
    (check: string, label: string) => {
      setExplaining(label)
      explainCheck(jobId, check)
        .then((r) => {
          // A closure_signal means the re-fetch itself found the posting gone,
          // so there is no model reason to show - say what was detected.
          const text = r.closure_signal
            ? r.reason ||
              (r.closure_signal === 'ats_gone'
                ? 'the job board reports this posting was deleted'
                : 'the link now bounces to a careers index, not this posting')
            : r.reason || 'no reason was recorded for this verdict'
          setReasons((prev) => ({ ...prev, [label]: text }))
        })
        .catch((e: unknown) => {
          toast.error(
            e instanceof Error ? e.message : 'could not explain this check',
          )
        })
        .finally(() => setExplaining(null))
    },
    [jobId],
  )

  const recheck = useCallback(
    (check: string, label: string) => {
      setRechecking(label)
      const model = checkModels.length > 0 ? chosenModel(check) : undefined
      fetch(`${BASE_PATH}/admin/api/checks/run`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          job_id: jobId,
          check,
          ...(model !== undefined ? { model } : {}),
        }),
      })
        .then(async (r) => {
          const d = (await r.json()) as {
            status?: string
            reason?: string
            closure_signal?: string
            model?: string
            error?: { code?: string; message?: string }
          }
          if (!r.ok) {
            // NO_CONTENT now means the live re-fetch failed just now
            // (transient, retryable); the API's message says so.
            throw new Error(
              d.error?.message ??
                (d.error?.code === 'NO_CONTENT'
                  ? 'could not fetch this posting just now; try again'
                  : 'the re-check failed'),
            )
          }
          // An explicit closure_signal means the re-fetch itself found the
          // posting gone (currently 'ats_gone': the ATS reports it deleted).
          const gone = typeof d.closure_signal === 'string'
          // The API stored the model that ran as this option's default;
          // mirror it so the menu remembers.
          if (typeof d.model === 'string') {
            setCheckDefaults((prev) => ({ ...prev, [check]: d.model! }))
          }
          // The listing badge reads job.closed_verdict, so a closed
          // re-check must move it too or the badge contradicts the
          // decision path below it until the next full load.
          if (check === 'closed' && d.status === 'rejected') {
            onClosedVerdict('closed')
          } else if (check === 'closed' && d.status === 'passed') {
            onClosedVerdict('open')
          }
          toast.success(
            gone
              ? `Re-fetched the live posting: ${
                  d.reason ??
                  (d.closure_signal === 'ats_gone'
                    ? 'the ATS reports it deleted'
                    : 'it is no longer reachable')
                }. Recorded as the latest verdict.`
              : `Recorded: ${d.status}. This is now the latest verdict and can change board visibility.`,
          )
        })
        .catch((e: Error) => toast.error(e.message))
        .finally(() => {
          setRechecking(null)
          setPathRevision((value) => value + 1)
        })
    },
    [jobId, checkModels, chosenModel, onClosedVerdict],
  )

  /** The model menu that rides beside a Re-check button. Rendered only
   *  when the options endpoint is deployed; the selection is remembered
   *  per check option by the server on every successful run. */
  const modelMenu = (option: string) =>
    checkModels.length > 0 ? (
      <Menu
        required
        label="Model"
        placeholder="model"
        className="shrink-0"
        // Only a REMEMBERED value renders as one: a session choice or the
        // server's stored default. The first-model fallback is applied at
        // submit (chosenModel), not asserted here, because a control in
        // the has-a-value state claims provenance the server never had.
        value={modelChoice[option] ?? checkDefaults[option] ?? null}
        options={checkModels.map((m) => ({ value: m, label: m }))}
        onChange={(v) =>
          v !== null && setModelChoice((prev) => ({ ...prev, [option]: v }))
        }
      />
    ) : null

  return (
    <DrawerSection label="How it got here">
      <DecisionPath
        endpoint={`${BASE_PATH}/api/v1/user/jobs/${jobId}/path`}
        revision={pathRevision}
        override={(step, consumer) =>
          step.check === 'closed' || step.check === 'clearance'
            ? reasons[step.check]
            : step.filter_id !== null && consumer
              ? reasons[consumer.name]
              : undefined
        }
        actions={(step, consumer) => {
          const shared = step.check === 'closed' || step.check === 'clearance'
          const filter = step.filter_id !== null && consumer !== null
          if (!shared && !filter) return null
          if (step.outcome !== 'passed' && step.outcome !== 'failed')
            return null
          const option = shared
            ? (step.check as string)
            : `filter:${step.filter_id}`
          const label = shared ? (step.check as string) : consumer!.name
          return (
            <>
              {!reasons[label] && (
                <ConfirmBtn
                  className="h-6 shrink-0 px-1.5 text-xs"
                  title="Re-reads the live posting and asks the model to explain this verdict. Uses your own AI budget and takes 10-20s."
                  disabled={explaining !== null}
                  confirm="Use my budget? Takes 10-20s"
                  onConfirm={() => explain(option, label)}
                >
                  {explaining === label ? 'Asking…' : 'Why?'}
                </ConfirmBtn>
              )}
              {isAdmin && (
                <>
                  {modelMenu(option)}
                  <ConfirmBtn
                    className="h-6 shrink-0 px-1.5 text-xs"
                    title="Re-fetches the live posting (can take 10-20s) and records a fresh verdict; this can change board visibility."
                    disabled={rechecking !== null}
                    confirm="Record a new verdict? Uses my budget"
                    onConfirm={() => recheck(option, label)}
                  >
                    {rechecking === label ? 'Fetching…' : 'Re-check'}
                  </ConfirmBtn>
                </>
              )}
            </>
          )
        }}
      />
    </DrawerSection>
  )
}
