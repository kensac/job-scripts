'use client'

/**
 * Page and panel structure: headers, panels, sections, labelled fields,
 * tabs and banners.
 */

import { useEffect, useRef, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { useEyebrow } from './shell'
import { labelType, Btn, SwitchX } from './controls'

/**
 * Ramp's header pattern: small ash eyebrow, display title (light weight,
 * tight), the collection count in ash beside it, actions on the right.
 */
export function PageHeader({
  title,
  count,
  description,
  actions,
}: {
  title: string
  count?: string | number | null
  /**
   * ReactNode, not string. Two workers hit this while moving mechanism
   * copy behind a `Hint`: the rule is one fact in the description with
   * the derivation one tap away, and a `string` prop makes the trailing
   * Hint impossible, so they were pushed into worse placements (a Hint in
   * the actions slot at the far top-right, and a sibling paragraph pulled
   * back up with a negative margin). A prop type that forces a workaround
   * at every call site is the prop's bug, not the call site's.
   */
  description?: ReactNode
  actions?: ReactNode
}) {
  const eyebrow = useEyebrow()
  return (
    <header className="mb-4">
      {/* The eyebrow is a LABEL for the title, so it wears the label
          register rather than sitting at 13px slate - where it read as a
          first line of body copy that happened to be above the heading. */}
      <div className={labelType}>{eyebrow}</div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-2">
        <h1 className="min-w-0 text-[26px] leading-[1.1] font-light tracking-[-0.02em] text-[var(--x-ink)]">
          {title}
        </h1>
        {count !== undefined && count !== null && (
          <span className="text-[15px] text-[var(--x-ash)] tabular-nums">
            {count}
          </span>
        )}
        {actions && (
          // flex-wrap: `Btn` is whitespace-nowrap, so a group of two long
          // action labels could neither wrap nor shrink and pushed the page
          // 163px wider than the viewport at 390. Measured, not theoretical.
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {actions}
          </div>
        )}
      </div>
      {description && (
        <p className="mt-1.5 text-sm text-[var(--x-slate)]">{description}</p>
      )}
    </header>
  )
}

/**
 * The heading of a panel or a section inside a page, with the sentence
 * that says what it is and (optionally) the controls that act on it.
 *
 * This existed already, 71 times, as a hand-typed
 * `<h2 className="text-sm text-[var(--x-ink)]">` with a
 * `<p className="mt-1 text-xs text-[var(--x-slate)]">` under
 * it - across six different treatments, and at the exact size, weight
 * and colour of the body text it was introducing. Nothing about it said
 * "heading" except that it came first. One primitive, one look: 14px at
 * weight 500 (the scope's only load-bearing use of weight), the
 * description at readable weight, and an `actions` slot so a panel's
 * controls stop being laid out a different way on every page.
 */
export function PanelHead({
  title,
  description,
  actions,
  flush,
  className,
}: {
  title: ReactNode
  description?: ReactNode
  /** Right-aligned controls on the title line. */
  actions?: ReactNode
  /** Inside a `Panel flush` (a panel whose body is a Ledger or a
   *  Toolbar), the head supplies its own padding. This was typed out
   *  thirty times as `px-4 pt-3` / `px-4 pt-3 pb-1`. */
  flush?: boolean
  className?: string
}) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-start gap-x-3 gap-y-2',
        flush && 'px-4 pt-3 pb-2',
        className,
      )}
    >
      {/* basis-48: with a zero basis the title never wrapped away from a
          long actions slot; it was squeezed instead, three lines for
          "Provider billing (openai)" at 390px. Now the actions drop to
          their own line when the two do not fit side by side. */}
      <div className="min-w-0 flex-1 basis-48">
        {/* 15px, one clear step above the 14px body it introduces. At
            14px it was the same size as the paragraph underneath and
            differed only by a 500 weight, which is not enough of a step
            to read as a heading: the eye needs size OR colour to rank
            two blocks, and weight alone was carrying it. */}
        <h2 className="text-[15px] leading-snug font-medium text-[var(--x-ink)]">
          {title}
        </h2>
        {description && (
          <p className="mt-1 text-[13px] text-[var(--x-slate)]">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex shrink-0 items-center gap-2">{actions}</div>
      )}
    </div>
  )
}

export function Panel({
  className,
  flush,
  ...props
}: React.ComponentProps<'div'> & { flush?: boolean }) {
  return (
    <div
      className={cn(
        'rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)]',
        flush ? '' : 'p-4',
        className,
      )}
      {...props}
    />
  )
}

/**
 * A section inside a drawer or a detail panel: the rule that separates it
 * from the section above, and optionally the label that names it. The
 * shape (`border-t border-[var(--x-hair)] pt-4`) was hand-typed 32 times
 * in four spellings; ten of them then added an h3, six a SectionLabel and
 * eleven nothing, so the same divider meant three different things
 * depending on which file you were reading.
 *
 * `first` drops the rule, for the section that opens a drawer.
 */
export function DrawerSection({
  label,
  first,
  actions,
  className,
  children,
}: {
  label?: ReactNode
  first?: boolean
  actions?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        first ? '' : 'border-t border-[var(--x-hair)] pt-4',
        className,
      )}
    >
      {label && (
        <div className="mb-2 flex items-center justify-between gap-3">
          <SectionLabel>{label}</SectionLabel>
          {actions}
        </div>
      )}
      {children}
    </div>
  )
}

/** Small tracked-uppercase ash heading that names a group of fields. */
export function SectionLabel({ children }: { children: ReactNode }) {
  return <div className={labelType}>{children}</div>
}

/**
 * A control with the word that says what it sets. Eighteen call sites
 * wrote their own label element above an Input, a Menu or a switch, in
 * two tones and three sizes, and several without an `htmlFor` - so the
 * label was a caption rather than something you could click to focus the
 * field.
 *
 * `hint` is the sentence under the control (a unit, a constraint). It is
 * rendered, not parked in a title attribute.
 */
export function LabeledField({
  label,
  htmlFor,
  hint,
  className,
  children,
}: {
  label: ReactNode
  /** Wire it to the control's id; without one the label cannot focus it. */
  htmlFor?: string
  hint?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <div className={cn('min-w-0', className)}>
      <label
        htmlFor={htmlFor}
        className="mb-1 block text-[11px] text-[var(--x-ash)]"
      >
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-[var(--x-slate)]">{hint}</p>}
    </div>
  )
}

/**
 * A switch with its label, as ONE control: the whole row toggles, which
 * is both a bigger target and the behaviour a reader expects of a
 * settings line. Thirteen hand-built versions existed across four
 * gratuitous class variants, and in most of them only the 36x20 switch
 * itself was clickable.
 */
export function SwitchRow({
  checked,
  onChange,
  label,
  description,
  disabled,
  className,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  label: ReactNode
  description?: ReactNode
  disabled?: boolean
  className?: string
}) {
  return (
    <label
      className={cn(
        'flex items-start gap-2.5 text-sm text-[var(--x-ink)]',
        disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer',
        className,
      )}
    >
      <span className="mt-px shrink-0">
        <SwitchX checked={checked} onChange={onChange} disabled={disabled} />
      </span>
      <span className="min-w-0">
        <span className="block">{label}</span>
        {description && (
          <span className="mt-0.5 block text-xs text-[var(--x-slate)]">
            {description}
          </span>
        )}
      </span>
    </label>
  )
}

/**
 * The grid `Field` has always been used inside and never owned: six
 * different column and gap combinations for the same thing, and two of
 * them stayed two columns at phone width, where two columns is one.
 */
export function FieldGrid({
  cols = 2,
  className,
  children,
}: {
  cols?: 2 | 3
  className?: string
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        'grid grid-cols-1 gap-x-4 gap-y-3',
        cols === 3 ? 'sm:grid-cols-3' : 'sm:grid-cols-2',
        className,
      )}
    >
      {children}
    </div>
  )
}

export function Field({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      {/* The label was 12px slate over a 14px ink value: near enough in
          size and tone that a column of Fields read as alternating lines
          rather than as labelled values. Ash at 11px puts the label in
          the same register as every other label in the app, and the pair
          sits closer together than it does to the next Field (proximity
          is what groups a label with its value, not a divider). */}
      <div className="text-[11px] text-[var(--x-ash)]">{label}</div>
      <div className="mt-0.5 text-sm text-[var(--x-ink)]">{value ?? ''}</div>
    </div>
  )
}

/**
 * The toolbar bar WITHOUT the search slot: a bordered row of filters,
 * counts or verbs under a panel head. `Toolbar`'s bar shape was re-typed
 * by hand seventeen times for the cases that have no search box, which is
 * how the two ended up with different paddings.
 */
export function ToolbarRow({
  className,
  children,
}: {
  className?: string
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-center gap-2 border-b border-[var(--x-hair)] px-3 py-2',
        className,
      )}
    >
      {children}
    </div>
  )
}

export function ActiveFilters({
  filters,
}: {
  filters: { key: string; label: string; onRemove: () => void }[]
}) {
  if (filters.length === 0) return null
  return (
    <ToolbarRow className="max-h-40 shrink-0 overflow-y-auto">
      <span className="text-xs text-[var(--x-slate)]">Filtered by</span>
      {filters.map((filter) => (
        <Btn
          key={filter.key}
          variant="outline"
          size="sm"
          aria-label={`Remove filter: ${filter.label}`}
          onClick={filter.onRemove}
          className="h-auto min-h-7 max-w-full py-1 [@media(hover:none)]:h-auto [@media(hover:none)]:min-h-9"
        >
          <span className="min-w-0 text-left break-words whitespace-normal">
            {filter.label}
          </span>
          <span aria-hidden="true">×</span>
        </Btn>
      ))}
    </ToolbarRow>
  )
}

export function TabRow({
  tabs,
}: {
  tabs: Array<{
    label: string
    /** Omit for no chip; null while the count loads. */
    count?: string | number | null
    active: boolean
    onClick: () => void
  }>
}) {
  const activeIndex = Math.max(
    0,
    tabs.findIndex((t) => t.active),
  )
  // On a phone the row scrolls, and a list opened from a link landed with
  // its own tab past the right edge: the page named a list the row did
  // not show. Bring the active tab into view when it changes, only.
  const rowRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    rowRef.current
      ?.querySelectorAll('button')
      [activeIndex]?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [activeIndex])
  // Roving tabindex + arrow keys: the ARIA tabs pattern puts ONE tab in the
  // tab order and moves between them with the arrows, so a keyboard user
  // does not have to tab through every tab to reach the content.
  const onKey = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const stepFor: Record<string, number> = {
      ArrowRight: 1,
      ArrowLeft: -1,
      Home: -activeIndex,
      End: tabs.length - 1 - activeIndex,
    }
    const delta = stepFor[e.key] ?? 0
    if (delta === 0) return
    e.preventDefault()
    const next = (activeIndex + delta + tabs.length) % tabs.length
    tabs[next]?.onClick()
    const row = e.currentTarget
    const btn = row.querySelectorAll('button')[next] as HTMLElement | undefined
    btn?.focus()
  }
  return (
    // The row scrolls inside itself rather than squeezing its children.
    // Measured at 390px with nine tabs: flex with no wrap and no scroller
    // crushed every tab to its 36px min-content width, which renders the
    // label VERTICALLY one character per line, and the row still ran 163px
    // past the viewport so the whole page scrolled sideways. Both halves of
    // that are fixed by letting the row scroll and refusing to shrink the
    // tabs. `shrink-0` is the half that stops the vertical text.
    // The hairline belongs to the WRAPPER, not to the scroller. It used
    // to sit on the scrolling row itself, and the active tab reached its
    // indicator over that line with `-mb-px`, which `overflow-x-auto`
    // then clipped: measured, the tab's bottom edge and the row's bottom
    // edge were the same pixel, so the only thing left marking the
    // selected tab was its weight. The indicator is 2px and lives inside
    // the tab's own box now, where nothing can clip it.
    <div className="border-b border-[var(--x-hair)]">
      <div
        ref={rowRef}
        role="tablist"
        onKeyDown={onKey}
        className="flex gap-6 overflow-x-auto"
      >
        {tabs.map((t) => (
          <button
            key={t.label}
            type="button"
            role="tab"
            aria-selected={t.active}
            // Chrome's accessibility tree reported three buttons and zero
            // tabs here: the row looked like tabs and announced as a row of
            // unrelated buttons, with no "2 of 5" and no selected state.
            tabIndex={t.active ? 0 : -1}
            onClick={t.onClick}
            className={cn(
              'shrink-0',
              // pt as well as pb: the tab was a 20px-tall target hanging off
              // the top of its own underline. cursor-pointer because a
              // <button> does not get one by default, so a row of tabs gave
              // the cursor no sign it could be clicked at all.
              'flex cursor-pointer items-center gap-1.5 border-b-2 pt-1 pb-2 text-sm transition-colors duration-200',
              // Weight encodes ROLE, never STATE. Bolding the selected tab
              // put a heavy smudge on one item of an otherwise even row,
              // and it changes that tab's WIDTH, so the row reshuffles
              // every time the selection moves. Selection is the indicator
              // and the ink, neither of which costs a reflow.
              t.active
                ? 'border-[var(--x-ink)] text-[var(--x-ink)]'
                : 'border-transparent text-[var(--x-slate)] hover:border-[var(--x-smoke)] hover:text-[var(--x-ink)]',
            )}
          >
            {t.label}
            {/* null is "count still loading": the chip keeps its place so
                the tabs after it do not slide when the number lands. */}
            {t.count !== undefined && (
              <span
                aria-hidden={t.count === null}
                className={cn(
                  'min-w-[3ch] rounded-md border border-[var(--x-hair)] px-1.5 py-px text-center text-xs font-normal text-[var(--x-slate)] tabular-nums',
                  t.count === null && 'animate-pulse text-transparent',
                )}
              >
                {t.count ?? '00'}
              </span>
            )}
          </button>
        ))}
      </div>
    </div>
  )
}

/**
 * The inline banner: a sentence about the state of this surface, with
 * the verb that answers it. Thirteen of these were hand-built across
 * five paddings (p-4, p-3, px-3 py-2, px-3 py-2.5, px-4 py-2) and four
 * tones, which is the same message wearing a different size depending on
 * which page you were on.
 *
 * Tone follows the palette's semantics, so a Notice never has to pick a
 * hex: `danger` = something is wrong, `warn` = a health warning, `good` =
 * it worked, `accent` = information worth acting on, `quiet` = a fact
 * about this surface that carries no polarity at all.
 *
 * `quiet` was added after the migration: six call sites across both apps
 * kept a hand-built box because every tone the primitive offered made a
 * CLAIM the sentence was not making (a deferred run, the context of a
 * queue, a note about what a list is showing). A primitive whose only
 * options are coloured pushes neutral information into a colour, which
 * is how "indigo never marks status" gets broken by accident.
 */
export function Notice({
  tone = 'quiet',
  actions,
  className,
  children,
}: {
  tone?: 'danger' | 'warn' | 'good' | 'accent' | 'quiet'
  actions?: ReactNode
  className?: string
  children: ReactNode
}) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-center gap-x-3 gap-y-2 rounded border px-3 py-2 text-sm',
        tone === 'danger' &&
          'border-[var(--x-danger-line)] bg-[var(--x-danger-wash)] text-[var(--x-danger)]',
        tone === 'warn' &&
          'border-[var(--x-warn-line)] bg-[var(--x-warn-wash)] text-[var(--x-warn)]',
        tone === 'good' &&
          'border-[var(--x-good-line)] bg-[var(--x-good-wash)] text-[var(--x-good)]',
        tone === 'accent' &&
          'border-[var(--x-accent-line)] bg-[var(--x-accent-wash)] text-[var(--x-ink)]',
        tone === 'quiet' &&
          'border-[var(--x-hair)] bg-[var(--x-wash)] text-[var(--x-slate)]',
        className,
      )}
      // danger interrupts; warn and good still need to REACH a screen
      // reader, and announced nothing at all before. quiet is inert by
      // definition, so it stays silent.
      role={
        tone === 'danger'
          ? 'alert'
          : tone === 'warn' || tone === 'good'
            ? 'status'
            : undefined
      }
    >
      <span className="min-w-0 flex-1">{children}</span>
      {actions && (
        <span className="flex shrink-0 items-center gap-2">{actions}</span>
      )}
    </div>
  )
}
