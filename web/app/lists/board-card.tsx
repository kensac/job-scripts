'use client'

import { useRouter } from 'next/navigation'
import { TabRow } from '@/app/admin/ui/kit'
import type { PublicJobListLink } from '@/lib/jobs/lists/types'
import type { ReactNode } from 'react'

/**
 * The board, in the internal board's own frame: one card the height of
 * the viewport, its lists as tabs along the top where the tracker puts
 * its lenses, and everything after that scrolling inside.
 *
 * Switching list is a tab, not a trip back to an index, which is the
 * gesture the internal board already teaches.
 */
export function BoardCard({
  lists,
  slug,
  children,
}: {
  lists: PublicJobListLink[]
  slug: string
  children: ReactNode
}) {
  const router = useRouter()
  return (
    <div className="flex h-dvh min-h-[480px] flex-col overflow-hidden border-[var(--x-hair)] bg-[var(--x-card)] md:h-[calc(100dvh-2.5rem)] md:rounded-lg md:border">
      <div className="border-b border-[var(--x-hair)] px-4 pt-2">
        <TabRow
          tabs={lists.map((l) => ({
            label: l.name,
            count: l.job_count,
            active: l.slug === slug,
            onClick: () => router.push(`/lists/${l.slug}`),
          }))}
        />
      </div>
      {children}
    </div>
  )
}
