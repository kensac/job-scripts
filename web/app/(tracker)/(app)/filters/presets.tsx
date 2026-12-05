'use client'

import { useCallback, useState } from 'react'
import { toast } from 'sonner'
import { Btn, Panel, PanelHead, SubLine, Tag } from '@/app/admin/ui/kit'
import { adoptFilterPreset } from '@/lib/jobs/tracker/client'
import type {
  FilterPreset,
  JobFilter,
  RunBlocked,
} from '@/lib/jobs/tracker/types'

/** The standard filters, each added to the user's own with one click. */
export function PresetsPanel({
  presets,
  filters,
  onAdopted,
}: {
  presets: FilterPreset[]
  filters: JobFilter[]
  onAdopted: (
    f: JobFilter,
    taskId: string | null,
    block: RunBlocked,
    message?: string | null,
  ) => void
}) {
  // Adoption learned this session (from a successful adopt or the
  // server's ALREADY_ADOPTED refusal). Name matching alone breaks on a
  // renamed filter; the wire carries no preset_id to match properly.
  const [adoptedPresetIds, setAdoptedPresetIds] = useState<
    Set<string | number>
  >(new Set())

  const adopt = useCallback(
    (preset: FilterPreset) => {
      adoptFilterPreset(preset.id)
        .then((r) => {
          setAdoptedPresetIds((prev) => new Set(prev).add(preset.id))
          onAdopted(r, r.task_id, r.run_blocked, r.run_blocked_message)
          toast.success(`Added "${preset.name}" to your filters.`)
        })
        .catch((e: unknown) => {
          const err = e as { code?: string; message?: string }
          if (err.code === 'ONE_FILTER') {
            toast.error(
              err.message ??
                'One filter runs at a time; turn the other off first.',
            )
            return
          }
          if ((e as { code?: string }).code === 'ALREADY_ADOPTED') {
            // The server is the adoption record; believe it. Name
            // matching misses a renamed filter, so without this the row
            // showed "Add" forever and every click was this refusal.
            setAdoptedPresetIds((prev) => new Set(prev).add(preset.id))
            toast('You already have this one.')
          } else {
            toast.error('could not add the filter')
          }
        })
    },
    [onAdopted],
  )

  if (presets.length === 0) return null
  return (
    <Panel>
      <PanelHead
        title="Standard filters"
        description="Ready-made filters you can add with one click. Once added they are yours to edit."
      />
      <ul className="mt-2 space-y-2">
        {presets.map((p) => {
          // A filter carrying preset_id is matched by provenance
          // (rename-proof); one without it (older API, or written
          // by hand) falls back to the name.
          const adopted =
            adoptedPresetIds.has(p.id) ||
            filters.some((f) =>
              f.preset_id != null
                ? String(f.preset_id) === String(p.id)
                : f.name === p.name,
            )
          return (
            <li
              key={p.id}
              className="flex items-start gap-2 rounded border border-[var(--x-hair)] p-2.5"
            >
              <div className="min-w-0 flex-1">
                <span className="text-sm text-[var(--x-ink)]">{p.name}</span>
                <SubLine>{p.description}</SubLine>
              </div>
              {adopted ? (
                <Tag tone="good">Added</Tag>
              ) : (
                <Btn variant="outline" size="sm" onClick={() => adopt(p)}>
                  Add
                </Btn>
              )}
            </li>
          )
        })}
      </ul>
    </Panel>
  )
}
