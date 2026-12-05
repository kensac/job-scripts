'use client'

import { useCallback, useEffect, useState } from 'react'
import type { ManagedBoardCost } from '@/app/admin/lib/api'
import {
  Band,
  BandSkeleton,
  DrawerSection,
  LoadState,
  Metric,
  RefreshButton,
} from '@/app/admin/ui/kit'
import { fmtCost, fmtInt } from '@/app/admin/lib/format'
import { req } from './request'
import { BASE_PATH } from '@/lib/base-path'

export function CostPanel({ boardId }: { boardId: number }) {
  const [cost, setCost] = useState<ManagedBoardCost | null | undefined>(
    undefined,
  )
  const [failed, setFailed] = useState(false)

  const load = useCallback(() => {
    setFailed(false)
    req<ManagedBoardCost>(
      `${BASE_PATH}/admin/api/managed-boards/${boardId}/cost`,
    )
      .then(setCost)
      .catch(() => setFailed(true))
  }, [boardId])

  useEffect(() => {
    setCost(undefined)
    load()
  }, [boardId, load])

  return (
    <DrawerSection label="Cost" actions={<RefreshButton onClick={load} />}>
      {failed && <LoadState state="error" noun="cost" />}
      {!failed && cost === undefined && <BandSkeleton cols={6} />}
      {!failed && cost && (
        <Band cols={6}>
          <Metric label="Calls (all time)" value={fmtInt(cost.calls)} />
          <Metric label="Tokens (all time)" value={fmtInt(cost.total_tokens)} />
          <Metric label="Cost (all time)" value={fmtCost(cost.cost_usd)} />
          <Metric label="Calls (7d)" value={fmtInt(cost.week_calls)} />
          <Metric label="Tokens (7d)" value={fmtInt(cost.week_tokens)} />
          <Metric label="Cost (7d)" value={fmtCost(cost.week_cost_usd)} />
        </Band>
      )}
    </DrawerSection>
  )
}
