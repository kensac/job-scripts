'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import {
  EmptyText,
  Menu,
  Panel,
  quietLink,
  RefreshButton,
  SectionLabel,
  Signal,
  TableSkeleton,
  Th,
  Ledger,
  LedgerHead,
  Td,
  LoadState,
  DrillCount,
} from '../ui/kit'
import { fmtDateTime, fmtInt, humanize } from '../lib/format'
import type { MailAnalytics } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/** Method labels the API emits, and what each one actually claims. */
const METHOD_NOTE: Record<string, string> = {
  unmatched: 'the matcher looked and found no application to attach this to',
  not_an_application:
    'the matcher correctly declined: this belongs to no application, such as a recruiter approach',
  'never attempted': 'no match has been run against this message at all',
  // An admin correction records method='manual' with a null application, so
  // it lands here as its own row. Without a note it is the one method on the
  // page with no explanation, and it is NOT the same as the matcher failing.
  manual: 'an admin recorded this by hand',
}

/**
 * The mail pipeline as distributions rather than examples.
 *
 * The per-message page answers "why did THIS message get that answer". This
 * answers "where is the pipeline wrong", which is a GROUP BY rather than a
 * hundred messages read by hand.
 *
 * Two framings here are load-bearing and easy to invert:
 *
 * The prefilter counterfactual is not an error count. The prefilter gates
 * nothing on purpose, because a filtered-out email is the one unrecoverable
 * loss in this pipeline: the posting closes and the thread does not come
 * back. The number is what a gate WOULD have cost, and it exists to decide
 * whether one could ever be afforded.
 *
 * The three matching methods look alike and mean different things: a failure,
 * an absence, and a correct refusal. They are never summed together.
 */
export function MailAnalyticsView() {
  const [days, setDays] = useState(0)
  const [data, setData] = useState<MailAnalytics | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    // Window flips race; a slow earlier response must not land over the
    // window the control now shows.
    let cancelled = false
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/mail-analytics?days=${days}`, {
      cache: 'no-store',
    })
      .then(async (r) => {
        if (cancelled) return null
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return (await r.json()) as MailAnalytics
      })
      .then((d) => {
        if (!d || cancelled) return
        setData(d)
        setState('ok')
      })
      .catch(() => {
        if (!cancelled) setState('error')
      })
    return () => {
      cancelled = true
    }
  }, [days, reloadKey])

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2">
        <Menu
          required
          value={String(days)}
          onChange={(v) => setDays(Number(v ?? '0'))}
          placeholder="All time"
          label="Window"
          options={[
            { value: '0', label: 'All time' },
            { value: '30', label: 'Last 30 days' },
            { value: '90', label: 'Last 90 days' },
            { value: '365', label: 'Last year' },
          ]}
        />
        <div className="ml-auto">
          <RefreshButton
            onClick={() => setReloadKey((k) => k + 1)}
            loading={state === 'loading'}
          />
        </div>
      </div>

      {state === 'missing' && (
        <LoadState state="missing" noun="mail analytics" />
      )}
      {state === 'error' && <LoadState state="error" noun="mail analytics" />}
      {state === 'loading' && <TableSkeleton rows={8} cols={5} />}

      {state === 'ok' && data && <Body data={data} days={days} />}
    </div>
  )
}

function Body({ data, days }: { data: MailAnalytics; days: number }) {
  const { corpus, prefilter, populations } = data
  const cell = (hit: boolean, jobRelated: boolean) =>
    prefilter.cells.find(
      (c) => c.prefilter_hit === hit && c.job_related === jobRelated,
    )?.messages ?? 0
  const dropped = prefilter.job_related_a_gate_would_have_dropped
  const total = prefilter.job_related_total

  return (
    <>
      <section className="space-y-2">
        <SectionLabel>Corpus</SectionLabel>
        <Signal>
          {fmtInt(corpus.messages)} messages, spanning{' '}
          {corpus.oldest ? fmtDateTime(corpus.oldest) : 'an unknown start'} to{' '}
          {corpus.newest ? fmtDateTime(corpus.newest) : 'now'}, of which{' '}
          {fmtInt(corpus.unclassified)} have no classification yet, which the
          message list cannot currently be filtered to.
        </Signal>
        {days > 0 && (
          <Signal hedged>
            This whole block is deliberately not windowed. How much mail exists,
            when it starts and how much is still unclassified are properties of
            the import rather than of a slice of it, so these describe every
            message regardless of the window above, while every section below
            describes the window.
          </Signal>
        )}
        {corpus.by_source.length > 0 && (
          <Panel flush>
            <Ledger>
              <LedgerHead>
                <Th>Source</Th>
                <Th right>Messages</Th>
              </LedgerHead>
              <tbody>
                {corpus.by_source.map((s) => (
                  <tr
                    key={s.source}
                    className="border-b border-[var(--x-hair)] last:border-0"
                  >
                    <Td nowrap className="py-2">
                      {humanize(s.source)}
                    </Td>
                    <Td num className="py-2">
                      {fmtInt(s.messages)}
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Ledger>
          </Panel>
        )}
      </section>

      <section className="space-y-2">
        <SectionLabel>What a prefilter gate would have cost</SectionLabel>
        {/* One claim, one Signal: the eight-sentence three-Signal stack
            was the blob the copy law names. */}
        <Signal>
          The prefilter gates nothing on purpose; a gate would have dropped{' '}
          {fmtInt(dropped)} of the {fmtInt(total)} job-related messages
          {total > 0 ? ` (${((dropped / total) * 100).toFixed(1)}%)` : ''}, and
          a dropped email is the one unrecoverable loss in this pipeline.
        </Signal>
        <Signal hedged>
          Every cell opens the messages behind it. The not-job-related column
          returns more than it counts, since that filter also matches messages
          nothing has classified yet.
        </Signal>
        <Panel flush>
          <Ledger minW={420}>
            <LedgerHead>
              <Th />
              <Th right>Job-related</Th>
              <Th right>Not job-related</Th>
            </LedgerHead>
            <tbody>
              <tr className="border-b border-[var(--x-hair)]">
                <Td className="py-2">
                  <Link
                    href={mailHref({ prefilter: 'true' })}
                    className={quietLink}
                  >
                    Prefilter matched
                  </Link>
                </Td>
                <Td num className="py-2">
                  <DrillCount
                    value={cell(true, true)}
                    href={mailHref({ prefilter: 'true', job_related: 'true' })}
                  />
                </Td>
                <Td num className="py-2">
                  <DrillCount
                    value={cell(true, false)}
                    href={mailHref({ prefilter: 'true', job_related: 'false' })}
                  />
                </Td>
              </tr>
              <tr>
                <Td className="py-2">
                  <Link
                    href={mailHref({ prefilter: 'false' })}
                    className={quietLink}
                  >
                    Prefilter did not match
                  </Link>
                </Td>
                {/* The 2,244: job-related mail the prefilter missed, and the
                    whole basis for deciding whether a gate is affordable. It
                    was unaskable until job_related existed, because kind is an
                    equality filter. */}
                <Td num className="py-2">
                  <DrillCount
                    value={cell(false, true)}
                    href={mailHref({ prefilter: 'false', job_related: 'true' })}
                  />
                </Td>
                <Td num className="py-2">
                  <DrillCount
                    value={cell(false, false)}
                    href={mailHref({
                      prefilter: 'false',
                      job_related: 'false',
                    })}
                  />
                </Td>
              </tr>
            </tbody>
          </Ledger>
        </Panel>
      </section>

      <section className="space-y-2">
        <SectionLabel>Classification</SectionLabel>
        <PopulationNote
          population={populations?.classification}
          fallback="Every message in the window, including those classified as not job related. The sections below count only the job-related ones, so the totals here are not comparable with theirs."
        />
        <Panel flush>
          <Ledger minW={680}>
            <LedgerHead>
              <Th>Kind</Th>
              <Th>Model</Th>
              <Th>Confidence</Th>
              <Th right>Messages</Th>
              <Th right>No company</Th>
              <Th right>Inferred deadlines</Th>
            </LedgerHead>
            <tbody>
              {data.classification.map((c, i) => (
                <tr
                  key={`${c.kind}-${c.model}-${c.confidence}-${i}`}
                  className="border-b border-[var(--x-hair)] last:border-0"
                >
                  <Td nowrap className="py-2">
                    {humanize(c.kind)}
                  </Td>
                  <Td nowrap className="py-2">
                    {c.model ?? ''}
                  </Td>
                  <Td nowrap className="py-2">
                    {c.confidence ? humanize(c.confidence) : ''}
                  </Td>
                  <Td num className="py-2">
                    <DrillCount
                      value={c.messages}
                      href={mailHref({ kind: c.kind })}
                    />
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(c.no_company)}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(c.inferred_deadlines)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Ledger>
        </Panel>
        <Signal hedged>
          Company is the field the matcher compares on, so a message classified
          without one cannot be attached to anything later. A rise in that
          column is a matching failure that has not happened yet.
        </Signal>
      </section>

      <section className="space-y-2">
        <SectionLabel>Matching</SectionLabel>
        <PopulationNote population={populations?.matching} />
        <Panel flush>
          <Ledger minW={620}>
            <LedgerHead>
              <Th>Kind</Th>
              <Th>Method</Th>
              <Th right>Messages</Th>
            </LedgerHead>
            <tbody>
              {data.matching.map((m, i) => (
                <tr
                  key={`${m.kind}-${m.method}-${i}`}
                  className="border-b border-[var(--x-hair)] last:border-0"
                >
                  <Td nowrap className="py-2">
                    {humanize(m.kind)}
                  </Td>
                  <Td className="py-2">
                    {humanize(m.method)}
                    {METHOD_NOTE[m.method] && (
                      <span className="text-[var(--x-ash)]">
                        {' '}
                        {METHOD_NOTE[m.method]}
                      </span>
                    )}
                  </Td>
                  <Td num className="py-2">
                    <DrillCount
                      value={m.messages}
                      href={mailHref({ kind: m.kind, method: m.method })}
                    />
                  </Td>
                </tr>
              ))}
            </tbody>
          </Ledger>
        </Panel>
        {data.matching.length === 0 && (
          <EmptyText>No job-related messages in this window.</EmptyText>
        )}
      </section>

      <section className="space-y-2">
        <SectionLabel>Sender domains</SectionLabel>
        <PopulationNote
          population={populations?.sender_domains}
          fallback="The forty busiest domains among job-related messages, not the whole set."
        />
        <Panel flush>
          <Ledger minW={480}>
            <LedgerHead>
              <Th>Domain</Th>
              <Th right>Messages</Th>
              <Th right>Attached to an application</Th>
            </LedgerHead>
            <tbody>
              {data.sender_domains.map((s) => (
                <tr
                  key={s.domain}
                  className="border-b border-[var(--x-hair)] last:border-0"
                >
                  <Td nowrap className="py-2">
                    {s.domain}
                  </Td>
                  <Td num className="py-2">
                    <DrillCount
                      value={s.messages}
                      href={mailHref({ q: s.domain })}
                    />
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(s.matched)} of {fmtInt(s.messages)}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Ledger>
        </Panel>
      </section>
    </>
  )
}

/**
 * What a section actually counted, in the server's own terms.
 *
 * The denominators are served rather than inferred: a frontend that encodes
 * which kinds a query excludes is encoding backend semantics it cannot see,
 * and it will keep asserting them after they change. When the API does not
 * send them (deployments before the field existed) this falls back to prose
 * that was true of that version, and renders nothing at all where there is no
 * fallback to give, rather than inventing a denominator.
 */
function PopulationNote({
  population,
  fallback,
}: {
  population?: {
    messages: number
    excludes: string[]
    domains_shown?: number
    domains_total?: number
  }
  fallback?: string
}) {
  if (!population) return fallback ? <Signal hedged>{fallback}</Signal> : null
  const excluded = population.excludes.map((e) => humanize(e).toLowerCase())
  const shown =
    population.domains_shown !== undefined &&
    population.domains_total !== undefined
      ? ` Showing the busiest ${fmtInt(population.domains_shown)} of ${fmtInt(
          population.domains_total,
        )} domains.`
      : ''
  return (
    <Signal hedged>
      Counted over {fmtInt(population.messages)} messages
      {excluded.length > 0
        ? `, excluding those classified as ${excluded.join(' and ')}`
        : ', including every kind'}
      .{shown}
    </Signal>
  )
}

/**
 * A link to the messages behind a number.
 *
 * The analytics endpoint and the list endpoint do not share a vocabulary for
 * one state: analytics synthesizes `never attempted` with a space, the list
 * filters on `never_attempted` with an underscore. Passing one to the other
 * unchanged matches nothing and renders an empty list that looks like an
 * answer, so the translation happens here, once.
 */
function mailHref(params: Record<string, string | undefined>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === '') continue
    q.set(k, k === 'method' ? v.replace(/ /g, '_') : v)
  }
  return `/admin/mail?${q.toString()}`
}
