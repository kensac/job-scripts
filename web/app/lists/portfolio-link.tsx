import { ArrowUpRight } from 'lucide-react'
import { quietLink } from '@/app/admin/ui/kit'

/**
 * Where these lists come from, on every page of them, when the instance
 * says: NEXT_PUBLIC_LISTS_CREDIT is the line of text and
 * NEXT_PUBLIC_LISTS_CREDIT_URL where it leads. Unset, there is no credit
 * line; the product does not name a person.
 *
 * It sits in the footer strip rather than the masthead on purpose: the
 * board is what someone came for, and a byline above the data was exactly
 * what made the first version read as a personal page with a table in it.
 */
const CREDIT = process.env.NEXT_PUBLIC_LISTS_CREDIT
const CREDIT_URL = process.env.NEXT_PUBLIC_LISTS_CREDIT_URL

export function PortfolioLink() {
  if (!CREDIT || !CREDIT_URL) return null
  return (
    <a
      href={CREDIT_URL}
      className={`inline-flex items-center gap-1 text-[var(--x-slate)] transition-colors hover:text-[var(--x-ink)] ${quietLink}`}
    >
      {CREDIT}
      <ArrowUpRight className="h-3 w-3 shrink-0" strokeWidth={1.5} />
    </a>
  )
}
