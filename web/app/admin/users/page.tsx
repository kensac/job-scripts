'use client'

import { useCallback } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { PageHeader, TabRow } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import { BudgetsTab } from './budgets-tab'
import { UserDetail } from './user-detail'
import { UsersTab, useUserList } from './users-tab'

/**
 * Everyone with a tracker account. The table is the overview; clicking a
 * row opens the full drill-down (spend, board, filters, activity), with the
 * selected user in the URL so it deep-links.
 */
export default function UsersPage() {
  const list = useUserList()

  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const tab = searchParams.get('tab') === 'budgets' ? 'budgets' : 'users'
  const setTab = useCallback(
    (t: 'users' | 'budgets') => {
      router.push(t === 'budgets' ? `${pathname}?tab=budgets` : pathname, {
        scroll: false,
      })
    },
    [router, pathname],
  )
  const rawId = searchParams.get('id')
  const selectedId =
    rawId !== null && /^\d+$/.test(rawId) ? Number(rawId) : null
  const setSelectedId = useCallback(
    (id: number | null) => {
      router.push(id === null ? pathname : `${pathname}?id=${id}`, {
        scroll: false,
      })
    },
    [router, pathname],
  )

  if (selectedId !== null) {
    return <UserDetail id={selectedId} onBack={() => setSelectedId(null)} />
  }

  return (
    <div>
      <PageHeader
        title={tab === 'budgets' ? 'Group budgets' : 'Users'}
        count={
          tab === 'budgets'
            ? undefined
            : list.status === 'ready'
              ? // The loaded slice is not the population: with more pages
                // behind, a bare number wears the corpus's clothes.
                `${fmtInt(list.shown)}${list.hasNextPage ? '+' : ''}`
              : undefined
        }
        description={
          tab === 'budgets'
            ? "Who may spend the owner's OpenAI key, how much, and on which models. Signups and every other app_config setting live on the Config page."
            : 'Everyone with a tracker account. Open one for their spend, board and activity.'
        }
      />

      <div className="mb-4">
        <TabRow
          tabs={[
            {
              label: 'Users',
              active: tab === 'users',
              onClick: () => setTab('users'),
            },
            {
              label: 'Budgets',
              active: tab === 'budgets',
              onClick: () => setTab('budgets'),
            },
          ]}
        />
      </div>

      {tab === 'budgets' && <BudgetsTab />}
      {tab === 'users' && <UsersTab list={list} onOpen={setSelectedId} />}
    </div>
  )
}
