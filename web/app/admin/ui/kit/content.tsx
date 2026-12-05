'use client'

/**
 * Figures and text: metrics, meters, prose, signals, timelines, and the
 * loading, empty and error states.
 */

import Link from 'next/link'
import { useState, type ReactNode } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { fmtInt } from '@/app/admin/lib/format'
import { labelType, quietLink } from './controls'

/** Quiet-monument stat: large light tnum number, muted label. */
export function Metric({
  label,
  value,
  caption,
  live,
  danger,
  href,
}: {
  label: string
  value: string
  caption?: ReactNode
  live?: boolean
  danger?: boolean
  /** Quiet navigation: the metric links out, arrow appears on hover. */
  href?: string
}) {
  const body = (
    <>
      <div className={cn('flex items-center gap-1', labelType)}>
        {label}
        {href && (
          <ArrowUpRight
            className="h-3 w-3 opacity-50 transition-opacity group-hover/metric:opacity-100"
            strokeWidth={1.5}
          />
        )}
      </div>
      <div
        className={cn(
          // `.rampx` sets overflow-wrap:anywhere so long ids break instead of
          // blowing out a flex row. On a NUMBER that rule is actively
          // harmful: at 390px it split "$1,284,905.33" across two lines
          // after the decimal point and "1,284,905,331,772" mid-group, and a
          // number broken mid-group is a number a reader can misread. A
          // value too large for its slot is the caller's formatting problem
          // (fmtInt/fmtCost compact it), not something to solve by cutting
          // the digits in half.
          // ...and if it still does not fit, it scrolls inside its own slot
          // rather than spilling across the metric beside it. Same
          // contract as a Ledger: overflow is contained, never shared.
          // leading-[1.15], not leading-none. A line box exactly as tall
          // as the font has no room for a descender, which nothing noticed
          // until this element also started clipping its overflow: measured
          // scrollHeight 26 against clientHeight 24, and the tails of g and
          // y were cut off every metric whose value is a word.
          // min-h holds one line for a value that is still '' (loading), so
          // the band does not grow by a line when it arrives.
          'mt-1 min-h-[1.15em] overflow-x-auto overflow-y-hidden text-[24px] leading-[1.15] font-light tracking-[-0.02em] [overflow-wrap:normal] tabular-nums',
          live
            ? 'text-[var(--x-good)]'
            : danger
              ? 'text-[var(--x-danger)]'
              : 'text-inherit',
        )}
      >
        {value}
      </div>
      {caption && (
        <div className="mt-1.5 text-xs leading-[1.45] text-[var(--x-slate)]">
          {caption}
        </div>
      )}
    </>
  )
  if (href) {
    return (
      <Link href={href} className="group/metric block min-w-0">
        {body}
      </Link>
    )
  }
  return <div className="min-w-0">{body}</div>
}

/** Full-bleed obsidian counter band (the one inverted surface). Children
 * inherit lightened muted tones via re-scoped variables. */
export function Band({
  children,
  cols = 4,
}: {
  children: ReactNode
  /** Metrics per row at full width (4 or 6). */
  cols?: 4 | 6
}) {
  return (
    <div
      className={cn(
        // gap-x > gap-y on purpose: a metric's own three lines must sit
        // closer to each other than to the metric beside them, or the
        // band reads as rows of labels and rows of numbers rather than
        // as four metrics (proximity does the grouping, not a rule).
        'grid grid-cols-2 gap-x-8 gap-y-5 rounded-lg border border-[var(--x-hair)] bg-[var(--x-band)] p-4',
        cols === 6 ? 'sm:grid-cols-3 lg:grid-cols-6' : 'sm:grid-cols-4',
      )}
    >
      {children}
    </div>
  )
}

/**
 * A `Band` while its numbers load: the same grid with `metrics` placeholder
 * metrics shaped like `Metric` (label, value, optional caption line), so it
 * is the loaded band's height at every breakpoint. A fixed-height block
 * matched one width and was off by a row of metrics everywhere else.
 */
export function BandSkeleton({
  cols = 4,
  metrics = cols,
  caption = false,
}: {
  cols?: 4 | 6
  metrics?: number
  /** The loaded metrics carry a caption line. */
  caption?: boolean
}) {
  return (
    <Band cols={cols}>
      {Array.from({ length: metrics }).map((_, i) => (
        <div key={i} className="min-w-0" aria-hidden>
          <Skeleton className="h-2.5 w-16" />
          <Skeleton className="mt-1.5 h-[27px] w-20" />
          {caption && <Skeleton className="mt-2 h-3 w-24" />}
        </div>
      ))}
    </Band>
  )
}

/**
 * A proportion, drawn. Ten hand-built bars used eight different track and
 * fill recipes, most of them paired with a hand-built caption row. The
 * bar is decoration and the FIGURE is the information, so the figure sits
 * beside the label and is always rendered.
 *
 * With neither `label` nor `right` it is just the bar, with no leading
 * margin: that is the form the dense ones want (a share bar inside a
 * ledger cell or a list row), and a caption row baked in was why six of
 * them could not adopt this without growing their row.
 *
 * Tone follows the palette: neutral smoke by default (a proportion has no
 * polarity), and a caller reaches for good/warn/danger only where the
 * claim that colour makes is true of the value.
 */
export function Meter({
  value,
  max,
  label,
  right,
  tone = 'neutral',
  'aria-label': ariaLabel,
  className,
}: {
  value: number
  max: number
  label?: ReactNode
  /** Name for the meter when `label` is not a plain string. */
  'aria-label'?: string
  /** The figure on the right of the caption row. */
  right?: ReactNode
  tone?: 'neutral' | 'good' | 'warn' | 'danger' | 'accent'
  className?: string
}) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0
  return (
    <div className={cn('min-w-0', className)}>
      {(label || right) && (
        // flex-wrap, and the label wraps rather than truncating. Two
        // measurements got us here: a shrink-0 figure with a non-shrinking
        // label crushed the label to one word per line, and `truncate`
        // (which implies white-space:nowrap) fixed the crush but made the
        // row's MIN-CONTENT its full text width, so the panel became the
        // widest thing on the page and took the viewport with it. Wrapping
        // costs a line and keeps both the label and the figure whole.
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 text-sm text-[var(--x-slate)]">
          <span className="min-w-0">{label}</span>
          {right && (
            <span className="shrink-0 text-[var(--x-ink)] tabular-nums">
              {right}
            </span>
          )}
        </div>
      )}
      <div
        role="meter"
        aria-valuenow={value}
        aria-valuemin={0}
        aria-valuemax={max}
        // Chrome's own accessibility tree reported this node as a meter
        // with a value and NO NAME, which announces as a bare number with
        // nothing saying what was measured. When the caption carries a
        // label the meter borrows it; otherwise the caller must say.
        aria-label={typeof label === 'string' ? label : ariaLabel}
        className={cn(
          'h-1.5 w-full overflow-hidden rounded-full bg-[var(--x-wash)]',
          (label || right) && 'mt-1.5',
        )}
      >
        <div
          style={{ width: `${pct}%` }}
          className={cn(
            'h-full rounded-full transition-[width] duration-500',
            tone === 'neutral' && 'bg-[var(--x-smoke)]',
            tone === 'good' && 'bg-[var(--x-good)]',
            tone === 'warn' && 'bg-[var(--x-warn)]',
            tone === 'danger' && 'bg-[var(--x-danger)]',
            tone === 'accent' && 'bg-[var(--x-accent)]',
          )}
        />
      </div>
    </div>
  )
}

/**
 * The quiet second line under a value: the host under a source name, the
 * date under a count. Fourteen copies of the same span, and the register
 * had already drifted (11px ash here, 12px slate there) - the kind of
 * difference a reader feels as untidiness without being able to name it.
 *
 * `tone` exists because one of those fourteen was a warn-coloured line
 * about pulls waiting, and a hard-coded ash meant the only way to keep
 * the colour was to keep the hand-built span. A subline that carries a
 * warning is still a subline; what changes is the claim, not the
 * register.
 */
export function SubLine({
  tone = 'ash',
  className,
  children,
}: {
  tone?: 'ash' | 'slate' | 'warn' | 'danger' | 'good'
  className?: string
  children: ReactNode
}) {
  return (
    <span
      className={cn(
        'block text-[11px]',
        tone === 'ash' && 'text-[var(--x-ash)]',
        tone === 'slate' && 'text-[var(--x-slate)]',
        tone === 'warn' && 'text-[var(--x-warn)]',
        tone === 'danger' && 'text-[var(--x-danger)]',
        tone === 'good' && 'text-[var(--x-good)]',
        className,
      )}
    >
      {children}
    </span>
  )
}

/**
 * Layout-stable loading placeholders: match final dimensions, no shift.
 *
 * `--x-hair`, not `--x-wash`. Wash measures 1.08:1 on a card and 1.03:1
 * on the canvas, which is not a faint skeleton, it is no skeleton: the
 * surface just looked empty while it loaded, and visibility of system
 * status is the one heuristic a loading state exists to serve. The pulse
 * was carrying the whole message, and a pulse between two shades of
 * nothing is still nothing.
 */
export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn('animate-pulse rounded bg-[var(--x-hair)]', className)}
    />
  )
}

/**
 * Body prose for text-heavy surfaces. The kit grew up around dense tables;
 * handed paragraphs, table defaults produce walls of text. Prose fixes the
 * failures at once: leading-relaxed (table line-height is too tight for
 * running text) and paragraph rhythm (8px between paragraphs). The measure
 * belongs to the CONTAINER, never the paragraph (narrow the page column or
 * panel if a line needs tracking back); Prose itself never caps width. Wrap
 * multi-paragraph content in one Prose block rather than styling each <p>.
 */
export function Prose({
  children,
  className,
  role,
}: {
  children: ReactNode
  className?: string
  role?: string
}) {
  return (
    <div
      role={role}
      className={cn(
        'space-y-2 text-sm leading-relaxed text-[var(--x-slate)] [&_strong]:font-medium [&_strong]:text-[var(--x-ink)]',
        className,
      )}
    >
      {children}
    </div>
  )
}

/**
 * Evidence-weighted prose for things that are POSSIBILITIES, not facts
 * (posting-intelligence signals, model rationales). The visual form is
 * the constraint: prose with inline figures, because a stat card or big
 * numeral ASSERTS and assertion is exactly what these must not do.
 *
 * Two weights, distinguishable without a legend:
 * - default: an observation or a well-powered signal, slate body text.
 * - hedged: weak evidence or a model's stated rationale, font-light ash -
 *   the weakest evidence literally weighs the least on the page.
 *
 * The evidence clause (sample size, source of the claim) renders ON the
 * signal, never in a tooltip. An absent signal renders NOTHING: no dashes,
 * no "unknown" - callers omit the element entirely.
 *
 * Voice rules (see DESIGN.md): attribute every claim to its source ("the
 * model cited...", "we watched...", "this board's feed..."); when an
 * observation has two readings, state both and conclude neither; no
 * semantic color anywhere - uncertainty has no polarity.
 */
export function Signal({
  hedged,
  evidence,
  children,
}: {
  /** Weak evidence or model-stated rationale: lighter voice. */
  hedged?: boolean
  /** What the claim rests on, e.g. "from 168 postings we watched". */
  evidence?: string
  children: ReactNode
}) {
  return (
    <p
      className={cn(
        // The hedge is carried by tone (ash vs slate), not by dropping to
        // weight 300 on both. At 14px/300 a hedged signal was hard to read
        // at all, which says something different from "weigh this less".
        'text-sm leading-relaxed',
        hedged ? 'text-[var(--x-ash)]' : 'text-[var(--x-slate)]',
      )}
    >
      {children}
      {evidence && (
        <span className="ml-1.5 text-xs text-[var(--x-ash)]">{evidence}</span>
      )}
    </p>
  )
}

/**
 * Load-bearing supplementary text (a derivation, a full list behind a
 * truncation) must not live in a title attribute alone: title has no
 * touch path, so on a phone it is information that does not exist. Hint
 * keeps the desktop tooltip AND toggles the same text inline on tap.
 */
export function Hint({
  text,
  children,
  className,
}: {
  text: string
  children: ReactNode
  className?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <span className={cn('inline', className)}>
      <span
        title={text}
        onClick={() => setOpen((v) => !v)}
        className={`cursor-help ${quietLink}`}
      >
        {children}
      </span>
      {open && (
        <span className="mt-1 block text-xs leading-relaxed text-[var(--x-ash)]">
          {text}
        </span>
      )}
    </span>
  )
}

/**
 * A count that drills into the rows it counted. Zero drills nowhere (an
 * empty filtered view answers nothing), and a count with no destination
 * renders as the plain figure. One primitive so the zero/null semantics
 * cannot fork per page, which is how its two page-local copies diverged.
 */
export function DrillCount({
  value,
  href,
}: {
  value: number
  href?: string | null
}) {
  if (!href || value === 0)
    return <span className="tabular-nums">{fmtInt(value)}</span>
  return (
    <Link href={href} className={`${quietLink} tabular-nums`}>
      {fmtInt(value)}
    </Link>
  )
}

/**
 * Append-only history as history, not a table: a bordered rule with dot
 * markers, entries supplied by the page (a status tag, a log line - the
 * kit owns the shape, never the content). Extracted at its second
 * page-local copy (tracker status timeline, mail histories), per the
 * one-consumer-is-a-pattern, two-is-a-primitive rule.
 */
export function Timeline({
  children,
  className,
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <ol
      className={cn(
        'relative ml-1.5 space-y-3 border-l border-[var(--x-hair)] pl-4',
        className,
      )}
    >
      {children}
    </ol>
  )
}

/**
 * `current` weights the dot (ash vs smoke) for the entry in force. That is
 * the only sanctioned distinction: a superseded entry is history, not
 * failure, so recency never wears a semantic color.
 */
export function TimelineEntry({
  current,
  children,
}: {
  current?: boolean
  children: ReactNode
}) {
  return (
    <li className="relative">
      <span
        className={cn(
          'absolute top-1 -left-[1.18rem] h-2 w-2 rounded-full ring-4 ring-[var(--x-card)]',
          current ? 'bg-[var(--x-ash)]' : 'bg-[var(--x-smoke)]',
        )}
      />
      {children}
    </li>
  )
}

/** Green dot + label while the event stream is connected. */
export function LiveBadge({ live }: { live: boolean }) {
  // Always in the layout, hidden until connected: returning null moved every
  // control beside it, and could wrap a toolbar onto a second line.
  return (
    <span
      aria-hidden={!live}
      className={cn(
        'flex items-center gap-1.5 text-xs text-[var(--x-good)]',
        !live && 'invisible',
      )}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-[var(--x-good)]" />
      live
    </span>
  )
}

export function CodeBlock({
  title,
  text,
}: {
  title: string
  text: string | null
}) {
  return (
    <div className="space-y-1.5">
      <div className="text-sm font-medium text-[var(--x-ink)]">{title}</div>
      {text ? (
        <pre
          tabIndex={0}
          className="max-h-96 overflow-auto rounded border border-[var(--x-hair)] bg-[var(--x-wash)] p-3 font-mono text-xs whitespace-pre-wrap text-[var(--x-ink)]"
        >
          {text}
        </pre>
      ) : (
        <div className="text-sm text-[var(--x-ash)]">(empty)</div>
      )}
    </div>
  )
}
