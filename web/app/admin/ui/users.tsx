'use client'

import { useEffect, useState } from 'react'
import { SetFilter, Skeleton } from './kit'
import { LEDGER_STEP } from '../lib/ledger-step'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The user vocabulary for admin filters: every account, as id and a
 * printable label, walked from the users connection once per mount.
 * Shared by every admin list that accepts `user=` (job-scripts #362), so
 * the queue's private page walk and its siblings do not each keep one.
 */
export interface AdminUserOption {
  id: number
  label: string
}

export function useAdminUsers(): {
  users: AdminUserOption[]
  failed: boolean
} {
  const [users, setUsers] = useState<AdminUserOption[]>([])
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let cancelled = false
    const walk = async () => {
      type Page = {
        nodes?: Array<{ id: number; email: string | null; name: string | null }>
        page_info?: { end_cursor: string | null; has_next_page: boolean }
      }
      const out: AdminUserOption[] = []
      let after: string | null = null
      // Every person, a ledger step at a time; capped well past any
      // plausible fleet size.
      for (let i = 0; i < 40; i++) {
        const qs = new URLSearchParams({ first: String(LEDGER_STEP) })
        if (after) qs.set('after', after)
        const r = await fetch(`${BASE_PATH}/admin/api/users?${qs}`, {
          cache: 'no-store',
        })
        if (!r.ok) throw new Error(String(r.status))
        const d = (await r.json()) as Page
        for (const u of d.nodes ?? []) {
          out.push({
            id: u.id,
            label: u.name || u.email || `user ${u.id}`,
          })
        }
        after = d.page_info?.end_cursor ?? null
        if (!d.page_info?.has_next_page || !after) break
      }
      return out
    }
    walk()
      .then((u) => {
        if (cancelled) return
        setUsers(u)
        setFailed(false)
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [])
  return { users, failed }
}

/**
 * The one user filter for every admin list. Renders only when the list's
 * envelope names "user" in `filterable` (by presence: an endpoint with no
 * user dimension, the fleet's workers say, lists nothing and shows
 * nothing). Values are user ids as strings, the shape the endpoint reads.
 */
export function UserFilter({
  filterable,
  values,
  onChange,
}: {
  filterable: readonly string[] | null
  values: string[]
  onChange: (v: string[]) => void
}) {
  const { users, failed } = useAdminUsers()
  if (!filterable || !filterable.includes('user')) return null
  if (users.length === 0) {
    // While the users load, a menu-sized placeholder holds the filter's
    // place: returning null widened the toolbar when they arrived.
    return failed ? (
      <span className="text-xs text-[var(--x-danger)]">
        user filter unavailable (users read failed)
      </span>
    ) : (
      <Skeleton className="h-8 w-28" />
    )
  }
  return (
    <SetFilter
      multi
      values={values}
      onChange={onChange}
      placeholder="Every user"
      label="User"
      options={users.map((u) => ({ value: String(u.id), label: u.label }))}
    />
  )
}
