'use client'

import { useCallback, useState } from 'react'
import {
  Btn,
  Drawer,
  DrawerSection,
  labelType,
  Notice,
  Signal,
  Skeleton,
} from '../ui/kit'
import { useJsonResource } from '../lib/use-json-resource'
import {
  fmtCompYearly,
  fmtDate,
  fmtDateTime,
  fmtInt,
  humanize,
} from '../lib/format'
import type { AdminCompany, AdminCompanyDetail } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Everything we can honestly say about one company NAME.
 *
 * Every claim here goes through the kit's `Signal` primitive, because all of
 * it is inferential and prose can carry doubt where a stat card cannot. Two
 * rules do most of the work:
 *
 * 1. A section exists only when its data does. The server omits anything
 *    below its sample floor, so a missing key means "not well powered" and
 *    the element disappears rather than rendering a dash or a zero, both of
 *    which read as measurements. Absence is the COMMON case here (`open` is
 *    omitted for ~92% of names and `applications` for nearly all), so the
 *    sparse drawer is the normal drawer, not a degenerate one.
 *
 * 2. Claims are attributed to whoever actually made them. "We found a pay
 *    range in 12 of 20 postings" is a fact about our extractor and is true;
 *    "they publish pay on 60% of roles" is a claim about the employer that
 *    the pipeline cannot support, since it cannot separate a posting with no
 *    pay in it from a posting whose pay we failed to read.
 */
export function CompanyDrawer({
  companyKey,
  name,
  onClose,
}: {
  /** The list's company_key; the drawer reads the name in full by it, so
   *  a deep link opens whether or not the list has reached its row. */
  companyKey: string | null
  /** The name as the list shows it, for the title while the detail loads. */
  name: string | null
  onClose: () => void
}) {
  const [revision, setRevision] = useState(0)
  const parse = useCallback((payload: unknown) => {
    const detail = payload as Partial<AdminCompanyDetail> | null
    if (!detail?.company) throw new Error('no company in the response')
    return detail as AdminCompanyDetail
  }, [])
  const detail = useJsonResource(
    companyKey === null
      ? null
      : `${BASE_PATH}/admin/api/company?key=${encodeURIComponent(companyKey)}`,
    parse,
    revision,
  )
  return (
    <Drawer
      open={companyKey !== null}
      onClose={onClose}
      title={detail.data?.company.company_name ?? name ?? companyKey ?? ''}
    >
      {detail.data ? (
        <CompanyBody
          company={detail.data.company}
          backlog={detail.data.coverage.messages_awaiting_classification}
        />
      ) : detail.error ? (
        <Notice
          tone="danger"
          actions={
            <Btn size="sm" onClick={() => setRevision((r) => r + 1)}>
              Retry
            </Btn>
          }
        >
          Could not load this company.
        </Notice>
      ) : (
        <div className="space-y-4" aria-busy="true">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-12 w-2/3" />
        </div>
      )}
    </Drawer>
  )
}

/**
 * A figure with its qualification physically attached to it.
 *
 * The on-screen version of what the payload does when it nests a caveat
 * inside the object it qualifies: the note cannot be detached from the number
 * it is about, and cannot be skipped separately from it. Facts get this
 * treatment. Anything genuinely inferential stays prose in a `Signal`,
 * because a figure set in type this size asserts, and a possibility must not.
 */
function Datum({
  value,
  label,
  children,
}: {
  value: React.ReactNode
  label: string
  children?: React.ReactNode
}) {
  return (
    <div className="border-l-2 border-[var(--x-smoke)] pl-3">
      <div className="text-[18px] leading-tight font-light text-[var(--x-ink)] tabular-nums">
        {value}
      </div>
      <div className={labelType}>{label}</div>
      {children && (
        <div className="mt-1 text-xs leading-relaxed text-[var(--x-ash)]">
          {children}
        </div>
      )}
    </div>
  )
}

function CompanyBody({
  company,
  backlog,
}: {
  company: AdminCompany
  backlog?: number
}) {
  const { comp, extraction, open, applications, repost } = company
  const total = company.total_postings_seen
  const missed = comp.n_total - comp.n_extracted
  // The headline for a company with no pay is WHY there is none, and the
  // commonest answer by far is that nothing ever looked.
  const neverLooked = comp.n_extracted === 0 && extraction.not_attempted > 0

  return (
    <div className="space-y-4">
      <DrawerSection label="Pay" first className="space-y-2">
        <Datum
          value={
            neverLooked
              ? 'Never attempted'
              : `${fmtInt(comp.n_extracted)} of ${fmtInt(comp.n_total)}`
          }
          label={
            neverLooked
              ? `no pay range read from any of ${fmtInt(total)} postings`
              : 'postings we read a pay range from'
          }
        >
          {neverLooked
            ? `The extractor never ran on ${fmtInt(extraction.not_attempted)} of them${
                extraction.ran_found_nothing > 0
                  ? ` and found nothing on the other ${fmtInt(extraction.ran_found_nothing)}`
                  : ''
              }. That is a fact about our extraction, not about what this company discloses.`
            : missed > 0
              ? `Of the ${fmtInt(missed)} we did not read one from, the extractor ran on ${fmtInt(extraction.ran_found_nothing)} without finding an amount and never attempted ${fmtInt(extraction.not_attempted)}. A posting with no pay in it and a posting whose pay we missed look the same from here.`
              : null}
        </Datum>
        {comp.by_currency.length > 0 && (
          <div className="space-y-1 pl-3">
            {comp.by_currency.map((c) => {
              const range = fmtCompYearly(c.min, c.max, c.currency)
              if (!range) return null
              return (
                <div key={c.currency ?? 'unrecorded'} className="text-sm">
                  <span className="text-[var(--x-ink)] tabular-nums">
                    {range}
                  </span>
                  <span className="text-[var(--x-ash)]">
                    {' '}
                    {c.currency
                      ? `${c.currency}, from ${fmtInt(c.n)}`
                      : `no currency recorded, from ${fmtInt(c.n)}`}
                  </span>
                </div>
              )
            })}
          </div>
        )}
      </DrawerSection>

      {open && (
        <DrawerSection label="Still answering" className="space-y-2">
          <Datum
            value={`${fmtInt(open.n_open)} of ${fmtInt(open.n_checked)}`}
            label="postings we re-checked still answer"
          >
            {open.last_checked_at
              ? `Last checked ${fmtDateTime(open.last_checked_at)}.`
              : null}
          </Datum>
        </DrawerSection>
      )}

      {repost && (
        <DrawerSection label="Repeated postings" className="space-y-2">
          <Datum
            value={`${fmtInt(repost.url_count)} URLs`}
            label={`${repost.title}, over ${fmtInt(repost.span_days)} days on one board`}
          >
            {fmtDate(repost.first_posted_at)} to{' '}
            {fmtDate(repost.last_posted_at)}. A text match on company and title,
            not verified corporate identity.
          </Datum>
          {/* Inferential, so it stays prose rather than becoming a figure. */}
          <Signal hedged>
            Repeated URLs read two ways and this data does not separate them:
            one requisition left open and relisted for months, or the same role
            genuinely recruited for again and again.
          </Signal>
        </DrawerSection>
      )}

      {applications && (
        <DrawerSection label="Your applications" className="space-y-2">
          <Datum
            value={fmtInt(applications.n)}
            label="applications under this name"
          >
            {applications.last_applied_at
              ? `Most recently ${fmtDate(applications.last_applied_at)}.`
              : null}
          </Datum>
          {applications.responses && (
            <Responses responses={applications.responses} backlog={backlog} />
          )}
          {Object.keys(applications.statuses).length > 0 && (
            <Datum
              value={Object.entries(applications.statuses)
                .map(([k, v]) => `${fmtInt(v)} ${humanize(k).toLowerCase()}`)
                .join(', ')}
              label="on your board"
            >
              An application with no row on your board still counts above but
              carries no status here, so these need not sum to it.
            </Datum>
          )}
        </DrawerSection>
      )}

      <DrawerSection label="How this is counted" className="space-y-2">
        <Signal hedged>
          Keyed on the company name exactly as each posting spelled it, not on a
          resolved company, so a second spelling counts as a second company and
          every figure above is a floor rather than a total.
        </Signal>
      </DrawerSection>
    </div>
  )
}

/**
 * Whether a company replies, and how long it takes.
 *
 * Counts, never a bare rate. `value` is null for nearly every company here
 * and that is the correct answer: three applications and one reply is one
 * reply, not a 33% response rate. The percentage is added only once the
 * server says the sample can carry one.
 *
 * The timing figure rests ONLY on applications dated by hand, because for
 * mail-derived ones the recorded date IS the first message we saw, which
 * makes the duration zero whenever a rejection arrives with nothing before
 * it. Its basis therefore travels with it.
 */
function Responses({
  responses,
  backlog,
}: {
  responses: NonNullable<NonNullable<AdminCompany['applications']>['responses']>
  backlog?: number
}) {
  const {
    replied,
    reached_outcome: outcome,
    days_to_first_outcome: t,
  } = responses
  const pct = (r: typeof replied) =>
    r.value === null || r.below_floor ? '' : ` (${(r.value * 100).toFixed(1)}%)`
  return (
    <Datum
      value={`${fmtInt(replied.numerator)} of ${fmtInt(replied.denominator)}`}
      label={`replied${pct(replied)}, ${fmtInt(outcome.numerator)} reached an outcome${pct(outcome)}`}
    >
      {t.median !== null ? (
        <>
          First outcome a median of {t.median} days after applying
          {t.p90 !== null ? `, nine in ten within ${t.p90}` : ''},{' '}
          {basisClause(t.basis, t.n)}.{' '}
        </>
      ) : null}
      {replied.numerator === 0 && backlog !== undefined && backlog > 0
        ? `No reply is not yet evidence of silence: ${fmtInt(backlog)} messages are still waiting to be classified.`
        : null}
    </Datum>
  )
}

/**
 * The evidence clause for a timing figure, keyed on the server's `basis`.
 *
 * A lookup rather than fixed copy, because the sentence makes a specific
 * factual claim about where the dates came from. If the basis ever changed
 * underneath it, fixed copy would go on asserting a provenance that had
 * stopped being true, which is the failure this whole surface exists to
 * avoid. An unrecognised basis keeps the sample size, which is true whatever
 * produced it, and drops the claim about how those applications were dated.
 */
const BASIS_CLAUSE: Record<string, (n: number) => string> = {
  tracker_dated_only: (n) =>
    `from the ${fmtInt(n)} applications you dated yourself`,
}

function basisClause(basis: string, n: number): string {
  return (
    BASIS_CLAUSE[basis] ?? ((x: number) => `from ${fmtInt(x)} applications`)
  )(n)
}
