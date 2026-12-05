'use client'

import { useCallback, useRef, type RefObject } from 'react'
import type { GridApi } from 'ag-grid-community'
import { EyeOff, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { Btn, ConfirmBtn, Menu, ToolbarRow } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import {
  bulkDeleteJobs,
  bulkPatchJobs,
  deleteJob,
} from '@/lib/jobs/tracker/client'
import {
  TrackerApiError,
  type JobPatch,
  type JobRow,
  type JobStatus,
} from '@/lib/jobs/tracker/types'

/**
 * The bar of actions over the selected rows. Mounted always, so the bulk
 * capability probe below is remembered for the session.
 */
export function SelectionBar({
  gridApiRef,
  selectedCount,
  showHidden,
  statusOptions,
  applyPatch,
  refreshData,
}: {
  gridApiRef: RefObject<GridApi<JobRow> | null>
  selectedCount: number
  showHidden: boolean
  statusOptions: string[]
  applyPatch: (jobId: string, patch: JobPatch) => void
  refreshData: () => void
}) {
  // Whether the API serves the one-request bulk write (PATCH/DELETE
  // /user/jobs with job_ids). Probed by attempting: a 404/405 means an
  // older deploy, and the answer is remembered for the session.
  const bulkCap = useRef<'unknown' | 'yes' | 'no'>('unknown')

  const bulkPatch = useCallback(
    (patch: JobPatch) => {
      const api = gridApiRef.current
      if (!api) return
      const nodes = api.getSelectedNodes().filter((n) => n.data)
      const ids = nodes
        .map((n) => Number(n.data!.job_id))
        .filter((v) => Number.isFinite(v))
      const fanOut = () => {
        for (const node of nodes) applyPatch(node.data!.job_id, patch)
      }
      api.deselectAll()
      if (bulkCap.current === 'no' || ids.length !== nodes.length) {
        // A 6,000-row fan-out is exactly what the bulk endpoint retires,
        // but an older API gets the old behavior rather than nothing.
        fanOut()
        if (patch.hidden !== undefined) refreshData()
        return
      }
      // Optimistic for the rows on screen; one request for the rest.
      for (const node of nodes) {
        if (node.data) node.setData({ ...node.data, ...patch })
      }
      bulkPatchJobs(ids, patch)
        .then((r) => {
          bulkCap.current = 'yes'
          if (r.skipped.length > 0) {
            // Not an error: those rows are not this user's to change.
            toast(
              `Updated ${fmtInt(r.updated)}; ${fmtInt(r.skipped.length)} not yours to change.`,
            )
          }
          // One re-pull reconciles autofilled dates and filtered-out
          // rows, instead of a cache purge per row.
          refreshData()
        })
        .catch((e: unknown) => {
          if (
            e instanceof TrackerApiError &&
            (e.status === 404 || e.status === 405)
          ) {
            bulkCap.current = 'no'
            fanOut()
            if (patch.hidden !== undefined) refreshData()
            return
          }
          toast.error('that bulk change did not save; reloading')
          refreshData()
        })
    },
    [gridApiRef, applyPatch, refreshData],
  )

  // Remove = drop the user's rows only; unlike hide, a removed job comes
  // back on the next filter run if it still passes.
  const bulkRemove = useCallback(() => {
    const api = gridApiRef.current
    if (!api) return
    const rawIds = api
      .getSelectedNodes()
      .map((n) => n.data?.job_id)
      .filter((id): id is string => Boolean(id))
    if (rawIds.length === 0) return
    api.deselectAll()
    const numeric = rawIds.map(Number).filter((v) => Number.isFinite(v))
    // Chunked, not one burst: a 6,000-row selection as parallel DELETEs
    // is a self-inflicted stampede on the fallback path too.
    const deleteInChunks = async () => {
      const results: Array<PromiseSettledResult<void>> = []
      for (let i = 0; i < rawIds.length; i += 10) {
        results.push(
          ...(await Promise.allSettled(
            rawIds.slice(i, i + 10).map((id) => deleteJob(id)),
          )),
        )
      }
      return results
    }
    const fanOut = () =>
      deleteInChunks().then((results) => {
        const failed = results.filter((r) => r.status === 'rejected').length
        if (failed === results.length) {
          toast.error(
            'Remove is not available yet; the backend update is on its way.',
          )
        } else {
          // A partial failure is not a success: 3 of 20 staying put while
          // the toast says "Removed 17" (and nothing else) misreports.
          toast.success(
            `Removed ${rawIds.length - failed} row${rawIds.length - failed === 1 ? '' : 's'}${
              failed > 0 ? `; ${failed} could not be removed` : ''
            }. They return next run if they still pass your filters.`,
          )
        }
        refreshData()
      })
    if (bulkCap.current === 'no' || numeric.length !== rawIds.length) {
      void fanOut()
      return
    }
    bulkDeleteJobs(numeric)
      .then((r) => {
        bulkCap.current = 'yes'
        toast.success(
          `Removed ${fmtInt(r.deleted)} row${r.deleted === 1 ? '' : 's'}. They return next run if they still pass your filters.`,
        )
        refreshData()
      })
      .catch((e: unknown) => {
        if (
          e instanceof TrackerApiError &&
          (e.status === 404 || e.status === 405)
        ) {
          bulkCap.current = 'no'
          void fanOut()
          return
        }
        toast.error('could not remove those rows; reloading')
        refreshData()
      })
  }, [gridApiRef, refreshData])

  if (selectedCount === 0) return null
  return (
    <ToolbarRow className="bg-[var(--x-wash)] text-sm">
      <span className="text-[var(--x-slate)] tabular-nums">
        {selectedCount} selected
      </span>
      {/* Unhide is reversible and stays one click; Hide is "gone for
          good" over a multi-row selection and Remove deletes rows,
          so both take the two-step confirm with the count. */}
      {showHidden ? (
        <Btn
          variant="outline"
          title="Bring these rows back into your board"
          onClick={() => bulkPatch({ hidden: false })}
        >
          <EyeOff className="h-3.5 w-3.5" strokeWidth={1.5} /> Unhide
        </Btn>
      ) : (
        <ConfirmBtn
          variant="outline"
          confirm={`Hide ${selectedCount} for good?`}
          title="Gone for good; future runs will not bring it back"
          onConfirm={() => bulkPatch({ hidden: true })}
        >
          <EyeOff className="h-3.5 w-3.5" strokeWidth={1.5} /> Hide
        </ConfirmBtn>
      )}
      {!showHidden && (
        <ConfirmBtn
          variant="outline"
          confirm={`Remove ${selectedCount}?`}
          title="Removes it for now; it returns next run if it still passes your filters"
          onConfirm={bulkRemove}
        >
          <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} /> Remove
        </ConfirmBtn>
      )}
      <Menu
        required
        value={null}
        onChange={(v) => {
          if (v === '__not_applied__') bulkPatch({ status: null })
          else if (v) bulkPatch({ status: v as JobStatus })
        }}
        placeholder="Set status…"
        label="Set status for selected rows"
        options={[
          { value: '__not_applied__', label: 'Not Applied (clear)' },
          ...statusOptions.map((s) => ({ value: s, label: s })),
        ]}
      />
      <Btn
        variant="ghost"
        onClick={() => {
          gridApiRef.current?.deselectAll()
        }}
      >
        Clear
      </Btn>
      <span className="text-xs text-[var(--x-ash)]">
        Hide is for good; Remove returns next run if it still passes.
      </span>
    </ToolbarRow>
  )
}
