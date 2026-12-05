'use client'

import { useState } from 'react'
import { Hint } from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import { sameCompanyish } from '@/lib/jobs/tracker/company-name'
import type { MatchEvidence } from '@/lib/jobs/tracker/types'

/**
 * What a match was made on, as three rows rather than seven sentences.
 *
 * The epistemics did not change and could not: still the model's reading,
 * still attributed, still refusing to assert a mismatch a string compare
 * cannot detect. What changed is the FORM. Seven stacked sentences at one
 * weight is a serialization of the evidence object, and someone working a
 * queue has to read all of it to find the line that decides anything.
 *
 * So the quote is the subject and carries the weight; the record facts
 * (domain, date, classification, model) collapse into one label-register
 * line, because a fact gets a label and not a sentence; and the system's
 * own reading sits apart and collapses past one thought. Every hedge
 * survives as a label, a collapsed line or a Hint: the claims keep their
 * qualifiers and lose their real estate.
 *
 * from_domain still leads the fact line because it is the only thing here
 * no model produced, and an ATS domain is the strongest signal a person
 * reads at a glance.
 */
export function MatchEvidenceView({
  evidence,
  applicationCompany,
  sentAt,
  showBody = true,
}: {
  evidence: MatchEvidence | null
  /** Printed beside the extracted company when the two differ. */
  applicationCompany: string | null
  /** When the message arrived, for the provenance line. */
  sentAt?: string | null
  /** The in-force match shows the message; superseded ones would repeat a
   *  whole email each and turn the drawer into a mailbox. */
  showBody?: boolean
}) {
  const [systemOpen, setSystemOpen] = useState(false)

  if (!evidence) {
    return (
      <p className="mt-2 border-l border-[var(--x-hair)] pl-3 text-[11px] text-[var(--x-ash)]">
        Not classified yet, so nothing has been recorded about why this message
        was attached.
      </p>
    )
  }

  const mention = evidence.mention
  const body = mention?.text ?? ''
  const hasMark =
    typeof mention?.start === 'number' &&
    typeof mention?.end === 'number' &&
    mention.start >= 0 &&
    mention.end > mention.start &&
    mention.end <= body.length
  // Offsets rather than a pre-highlighted string, so the body stays exactly
  // what the sender wrote and the marking is ours.
  const marked = hasMark ? (
    <>
      {body.slice(0, mention.start as number)}
      <mark className="bg-[var(--x-wash)] text-[var(--x-ink)]">
        {body.slice(mention.start as number, mention.end as number)}
      </mark>
      {body.slice(mention.end as number)}
    </>
  ) : (
    body
  )
  const companyDiffers =
    Boolean(evidence.extracted_company) &&
    Boolean(applicationCompany) &&
    !sameCompanyish(evidence.extracted_company, applicationCompany)

  // Record facts in one line. Each is dropped rather than rendered empty:
  // a label over a blank claims a measurement nobody made.
  const facts: React.ReactNode[] = []
  if (evidence.from_domain) {
    facts.push(
      <span key="d" className="font-mono text-[var(--x-ink)]">
        {evidence.from_domain}
      </span>,
    )
  }
  if (sentAt) facts.push(<span key="t">{fmtDateTime(sentAt)}</span>)
  if (evidence.classified_as) {
    facts.push(
      <span key="c">
        {evidence.classified_as}
        {evidence.classifier_confidence
          ? ` ${evidence.classifier_confidence}`
          : ''}
      </span>,
    )
  }
  if (evidence.classifier_model) {
    facts.push(<span key="m">{evidence.classifier_model}</span>)
  }

  return (
    <div className="mt-2 min-w-0 space-y-1 border-l border-[var(--x-hair)] pl-3 break-words">
      {/* 1. The subject: the message itself, marked in place. An excerpt
             followed by a button to read the same message again showed the
             text twice and left the joining to the reader. */}
      {showBody && mention?.text && (
        <p className="text-sm leading-relaxed whitespace-pre-wrap text-[var(--x-ink)]">
          {marked}
        </p>
      )}

      {/* 2. Record facts: one line, labels rather than sentences. */}
      {facts.length > 0 && (
        <div className="flex flex-wrap items-baseline gap-x-2 text-[11px] text-[var(--x-ash)]">
          {facts.map((f, i) => (
            <span key={i} className="flex min-w-0 items-baseline gap-x-2">
              {i > 0 && <span aria-hidden>·</span>}
              {f}
            </span>
          ))}
        </div>
      )}

      {/* 3. The system's voice, apart and collapsed. The two honest
             absences stay one line each: expanding them would reveal
             nothing, and they are findings rather than commentary. */}
      {!evidence.extracted_company ? (
        <p className="text-[11px] text-[var(--x-ash)]">
          The classifier read no company out of this message, so the match did
          not rest on one.
        </p>
      ) : companyDiffers ? (
        <button
          type="button"
          onClick={() => setSystemOpen((v) => !v)}
          className="block text-left text-[11px] text-[var(--x-ash)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px]"
        >
          Read as {evidence.extracted_company}; this application is{' '}
          {applicationCompany}
          {systemOpen && (
            <span className="mt-1 block">
              Tiers two and three match on the company the classifier read, so a
              wrong reading produces a wrong match that looks no different from
              a right one. The strings differing is not proof either way: a
              company writes its own name several ways.
            </span>
          )}
        </button>
      ) : (
        <p className="text-[11px] text-[var(--x-ash)]">
          Read as{' '}
          <Hint text="The company the classifier read out of the message. Tiers two and three match on this string rather than on the body, so a wrong reading produces a wrong match.">
            {evidence.extracted_company}
          </Hint>
        </p>
      )}

      {showBody && mention?.text && !hasMark && evidence.extracted_company && (
        <p className="text-[11px] text-[var(--x-ash)]">
          Nothing is marked because {evidence.extracted_company} does not appear
          in the text: the classifier read it from a signature or a logo rather
          than a sentence.
        </p>
      )}
    </div>
  )
}
