import { redirect } from 'next/navigation'

/**
 * Filter insight merged into the Filters page: a filter and what it rejected
 * are one subject, and Kanishk read the separation as arbitrary because it
 * was. This route survives as a redirect rather than a deletion because a
 * link someone has already sent is a promise, and `?hash=` deep links open a
 * specific filter version's drawer.
 */
export default async function FilterInsightRedirect({
  searchParams,
}: {
  searchParams: Promise<{ hash?: string }>
}) {
  const { hash } = await searchParams
  redirect(
    hash
      ? `/admin/presets?tab=insight&hash=${encodeURIComponent(hash)}`
      : '/admin/presets?tab=insight',
  )
}
