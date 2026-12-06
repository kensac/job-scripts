import type { Metadata } from 'next'
import Link from 'next/link'
import { ArrowUpRight } from 'lucide-react'
import {
  EmptyText,
  FooterBar,
  Ledger,
  LedgerHead,
  Td,
  Th,
  ThemeToggle,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import { getPublicJobLists } from '@/lib/jobs/lists/server'
import { JobListApiError } from '@/lib/jobs/lists/types'
import { ListsCredit } from './lists-credit'
import { WEBSITE_URL } from '@/lib/constants'

/**
 * NOT CACHED, deliberately.
 *
 * `published` is a visibility boundary, and a cached page is a page that
 * keeps serving a board after it stops being public. Measured on
 * production: a board unpublished at the source answered 404 at the API
 * immediately, while this route still shipped its rendered rows, real
 * postings and all, inside a 200. Whatever the exact interaction of ISR,
 * stale-while-revalidate and streaming that produced it, the lesson is
 * the same: five minutes of "probably fine" is not a property you want on
 * a takedown.
 *
 * The cost is one upstream call per render, which the API answers behind
 * its own ETag, so the expensive part (the projection query) is what gets
 * skipped on a revalidation anyway.
 */
export const dynamic = 'force-dynamic'

export const metadata: Metadata = {
  title: 'Job lists',
  description:
    'Job boards kept current automatically: selective early-career tech roles, and a public mirror of one job search.',
  alternates: { canonical: '/lists' },
  openGraph: {
    title: 'Job lists',
    description:
      'Job boards kept current automatically: selective early-career tech roles, and a public mirror of one job search.',
    url: `${WEBSITE_URL}/lists`,
    type: 'website',
  },
}

/**
 * The index is a ledger of boards, not a grid of marketing cards: the
 * reader's question is "which of these covers what I want, and how much
 * is on it", which is three columns and a row each.
 *
 * A failed fetch is NOT caught here. It throws, the error boundary
 * renders a failure with a retry, and a reader never sees an empty board
 * list that actually means the API is down.
 */
export default async function JobListsIndex() {
  let index: Awaited<ReturnType<typeof getPublicJobLists>>
  try {
    index = await getPublicJobLists()
  } catch (err) {
    // An instance publishes no lists until an administrator turns
    // public_job_lists_enabled on, which is the default. That is an answer
    // for the visitor, not a failure to retry.
    if (err instanceof JobListApiError && err.code === 'PUBLIC_LISTS_OFF')
      return <ListsOff />
    throw err
  }
  const { job_lists: lists, credit } = index

  return (
    <div className="overflow-hidden rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)]">
      {lists.length === 0 ? (
        <EmptyText>
          No lists are published yet. They appear here as soon as one is.
        </EmptyText>
      ) : (
        <Ledger minW={640}>
          <LedgerHead>
            <Th>List</Th>
            <Th right>Jobs</Th>
            <th className="w-8" />
          </LedgerHead>
          <tbody>
            {lists.map((l) => (
              <Tr key={l.slug}>
                <Td className="py-3">
                  <Link href={`/lists/${l.slug}`} className="block">
                    <span className="text-sm text-[var(--x-ink)]">
                      {l.name}
                    </span>
                    <span className="mt-0.5 block text-xs text-[var(--x-slate)]">
                      {l.description}
                    </span>
                  </Link>
                </Td>
                <Td num className="py-3 align-top text-sm">
                  {fmtInt(l.job_count)}
                </Td>
                <Td className="w-8 py-3 pr-3 align-top">
                  <ArrowUpRight
                    className="ml-auto h-3.5 w-3.5 text-[var(--x-ash)]"
                    strokeWidth={1.5}
                  />
                </Td>
              </Tr>
            ))}
          </tbody>
        </Ledger>
      )}
      <FooterBar
        left={
          <span>
            {lists.length === 1 ? '1 list' : `${fmtInt(lists.length)} lists`}
          </span>
        }
        right={
          // The board carries the theme control in its toolbar; the index
          // has no toolbar and, on purpose, no masthead, so it sits in the
          // footer strip beside the credit, reachable at any width.
          <div className="flex items-center gap-3">
            <ListsCredit credit={credit} />
            <ThemeToggle />
          </div>
        }
      />
    </div>
  )
}

function ListsOff() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center p-8">
      <div className="max-w-sm text-center">
        <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
          No public lists here
        </h1>
        <p className="mt-3 text-sm text-[var(--x-slate)]">
          This tracker does not publish job lists. An administrator can turn
          them on in the admin config (public_job_lists_enabled).
        </p>
      </div>
    </div>
  )
}
