import { ArrowUpRight } from 'lucide-react'
import { quietLink } from '@/app/admin/ui/kit'
import type { PublicListsCredit } from '@/lib/jobs/lists/types'

/**
 * Who runs these lists, on every page of them, when the instance says: the
 * `public_lists_credit` and `public_lists_credit_url` settings, which the
 * public API serves with each page. Unset, there is no credit line; the
 * product does not name a person.
 *
 * Read at runtime, not from the build: a value inlined by `next build` is
 * whatever the published image was built with, which is nothing, so no
 * instance could ever have turned it on.
 *
 * It sits in the footer strip rather than a masthead on purpose: the board
 * is what someone came for, and a byline above the data was exactly what
 * made the first version read as a personal page with a table in it.
 */
export function ListsCredit({
  credit,
}: {
  credit: PublicListsCredit | null | undefined
}) {
  // The API refuses anything but http(s) on save; this holds even against
  // an API that did not.
  if (!credit?.text || !/^https?:\/\//i.test(credit.url)) return null
  return (
    <a
      href={credit.url}
      rel="noopener"
      className={`inline-flex items-center gap-1 text-[var(--x-slate)] transition-colors hover:text-[var(--x-ink)] ${quietLink}`}
    >
      {credit.text}
      <ArrowUpRight className="h-3 w-3 shrink-0" strokeWidth={1.5} />
    </a>
  )
}
