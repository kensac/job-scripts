'use client'

/**
 * Buttons, inputs, tags and links, plus the two shared class registers
 * (`labelType`, `quietLink`).
 */

import Link from 'next/link'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Loader2, RefreshCw } from 'lucide-react'
import { cn } from '@/lib/utils'

/**
 * The label register: the tracked-uppercase ash line that names a column,
 * a field group, or a metric. It was 10px at weight 400 with 0.06-0.08em
 * of tracking, which is below this app's own stated floor ("11px ash for
 * the label register, never smaller") and reads worse than the number it
 * is measured at: uppercase loses the ascender/descender cues a reader
 * uses for word shape, and tracking pulls the strokes further apart, so
 * 10px tracked ash is doing three things at once that each cost
 * legibility. One step up in size, one in weight, one back in tracking
 * buys all of it back and costs about two pixels of row height.
 */
export const labelType =
  'text-[11px] font-medium tracking-[0.04em] uppercase text-[var(--x-ash)]'

/**
 * The resting-state affordance pair (things must look clickable BEFORE
 * hover, not only on it):
 * - `quietLink`: inline clickable text or numbers - dotted smoke underline
 *   at rest, solid on hover. Never blue.
 * - `RowChevron`: the last cell of a row that opens a drawer or detail -
 *   an ash chevron present at rest, darkening on row hover (needs `group`
 *   on the row, and a matching `<td className="w-8" />` in the header).
 */
export const quietLink =
  'underline decoration-[var(--x-rule)] decoration-dotted underline-offset-[3px] hover:decoration-solid hover:decoration-[var(--x-ash)]'

export function Btn({
  variant = 'outline',
  size = 'md',
  className,
  href,
  ...props
}: React.ComponentProps<'button'> & {
  variant?: 'primary' | 'strong' | 'outline' | 'ghost'
  /**
   * `sm` is the row size: the one button that sits inside a table row or
   * a dense header (the row-actions law). It used to be a class string
   * copied into thirty call sites; a size is a kit fact.
   */
  size?: 'md' | 'sm'
  /** Navigation wearing the button uniform: renders a real anchor (via
   *  next/link) so cmd-click and middle-click open tabs. A Btn that
   *  routes somewhere should use this, never onClick+router.push. */
  href?: string
}) {
  const classes = cn(
    'inline-flex items-center justify-center gap-1.5 rounded whitespace-nowrap transition-colors duration-200 disabled:cursor-not-allowed disabled:opacity-50',
    // Both sizes used to land on 28px, so `size` bought nothing visually
    // and the default button sat under the 32px that reads as a real
    // control. md is 32, sm (the row size) stays 28, and both go to 36
    // where there is no hover - a 28px tap target is under WCAG 2.5.8's
    // floor once a finger rather than a cursor is aiming at it.
    size === 'sm'
      ? 'h-7 px-2 text-xs [@media(hover:none)]:h-9 [@media(hover:none)]:px-2.5'
      : 'h-8 px-3 text-sm [@media(hover:none)]:h-9',
    variant === 'primary' &&
      'bg-[var(--x-accent)] text-[var(--x-on-accent)] hover:bg-[var(--x-accent-hover)]',
    variant === 'strong' &&
      'bg-[var(--x-obsidian)] text-white hover:bg-[var(--x-strong-hover)]',
    // --x-rule, not --x-hair: an outline button sitting on a Panel is
    // bg-card on bg-card, so its BORDER is the entire thing that says a
    // control is there. At the hairline's 1.26:1 it said nothing, which
    // is the "if it does something it looks like it does something" law
    // failing on the most common control in the app.
    variant === 'outline' &&
      'border border-[var(--x-rule)] bg-[var(--x-card)] text-[var(--x-ink)] hover:border-[var(--x-ash)] hover:bg-[var(--x-wash)]',
    variant === 'ghost' &&
      // Transparent border, not no border: an outline and a ghost sitting
      // in the same action row were 2px different in width, so the pair
      // never quite lined up.
      'border border-transparent text-[var(--x-slate)] hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)]',
    className,
  )
  if (href) {
    // A disabled navigation is not a link: render the disabled button so
    // the prop is honoured instead of silently dropped (a `<Btn href
    // disabled>` used to render an enabled anchor). The remaining button
    // props that make sense on an anchor travel through.
    if (props.disabled) {
      return (
        <button type="button" className={classes} disabled>
          {props.children}
        </button>
      )
    }
    return (
      <Link
        href={href}
        className={classes}
        title={props.title}
        aria-label={props['aria-label']}
        onClick={
          props.onClick as unknown as React.MouseEventHandler<HTMLAnchorElement>
        }
      >
        {props.children}
      </Link>
    )
  }
  return <button type="button" className={classes} {...props} />
}

/**
 * Two-step destructive confirm: first click arms (danger fill + confirm
 * content), second click fires. Arms until the user either confirms or
 * interacts anywhere else - deliberately NO expiry timer: a silent timeout
 * turned slow deliberation into "confirm re-arms and nothing happens".
 */
export function ConfirmBtn({
  variant = 'ghost',
  size,
  className,
  confirm,
  onConfirm,
  disabled,
  title,
  'aria-label': ariaLabel,
  children,
}: {
  variant?: 'primary' | 'strong' | 'outline' | 'ghost'
  size?: 'md' | 'sm'
  className?: string
  /** Armed-state content (e.g. "Really delete 3?"). */
  confirm: ReactNode
  onConfirm: () => void
  disabled?: boolean
  title?: string
  /** Required in practice for an icon-only confirm: a `title` is a
   *  tooltip, not a name, and five destructive controls in these apps
   *  announced as an unlabelled button. */
  'aria-label'?: string
  children: ReactNode
}) {
  const [armed, setArmed] = useState(false)
  const ref = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!armed) return
    const onDown = (e: Event) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setArmed(false)
      }
    }
    document.addEventListener('pointerdown', onDown)
    return () => document.removeEventListener('pointerdown', onDown)
  }, [armed])
  return (
    <Btn
      ref={ref}
      variant={armed ? 'strong' : variant}
      size={size}
      title={title}
      aria-label={ariaLabel}
      disabled={disabled}
      className={cn(
        armed
          ? 'bg-[var(--x-danger)] text-[var(--x-on-accent)] hover:bg-[var(--x-danger)]'
          : className,
      )}
      onClick={(e) => {
        // The arming click is a click too: inside a clickable row it must
        // not also open the row (the law names this case). The control
        // owns the stop rather than trusting every call site to wrap it.
        e.stopPropagation()
        if (!armed) {
          setArmed(true)
          return
        }
        setArmed(false)
        onConfirm()
      }}
    >
      {armed ? confirm : children}
    </Btn>
  )
}

export function SwitchX({
  checked,
  onChange,
  onCheckedChange,
  disabled,
  'aria-label': ariaLabel,
  className,
  id,
}: {
  checked: boolean
  onChange?: (v: boolean) => void
  /** Compat with the shared Switch's prop name. */
  onCheckedChange?: (v: boolean) => void
  disabled?: boolean
  'aria-label'?: string
  className?: string
  id?: string
}) {
  const fire = onChange ?? onCheckedChange
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      disabled={disabled}
      onClick={() => fire?.(!checked)}
      className={cn(
        'relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full transition-colors duration-200 disabled:cursor-not-allowed disabled:opacity-50',
        checked ? 'bg-[var(--x-ink)]' : 'bg-[var(--x-smoke)]',
        className,
      )}
    >
      <span
        className={cn(
          'inline-block h-4 w-4 transform rounded-full bg-[var(--x-card)] transition-transform duration-200',
          checked ? 'translate-x-[18px]' : 'translate-x-0.5',
        )}
      />
    </button>
  )
}

export function Input({ className, ...props }: React.ComponentProps<'input'>) {
  return (
    <input
      className={cn(
        // A field's boundary is the only thing that says "type here":
        // bg-card inside a bg-card Panel with a 1.26:1 border was a
        // field you had to already know was there. --x-rule clears the
        // 3:1 that WCAG 1.4.11 asks of a control boundary.
        'min-h-8 rounded border border-[var(--x-rule)] bg-[var(--x-card)] px-2.5 py-1 text-sm transition-colors outline-none placeholder:text-[var(--x-ash)] focus:border-[var(--x-accent)]',
        className,
      )}
      {...props}
    />
  )
}

export function TextArea({
  className,
  ...props
}: React.ComponentProps<'textarea'>) {
  return (
    <textarea
      className={cn(
        'rounded border border-[var(--x-rule)] bg-[var(--x-card)] px-2.5 py-1.5 text-sm leading-relaxed transition-colors outline-none placeholder:text-[var(--x-ash)] focus:border-[var(--x-accent)]',
        className,
      )}
      {...props}
    />
  )
}

/** Manual refresh (polling is gone; live events + this button). */
export function RefreshButton({
  onClick,
  loading,
}: {
  onClick: () => void
  loading?: boolean
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Refresh now"
      title="Refresh now"
      className="flex h-7 w-7 items-center justify-center rounded border border-[var(--x-rule)] bg-[var(--x-card)] text-[var(--x-slate)] transition-colors duration-200 hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)] [@media(hover:none)]:h-9 [@media(hover:none)]:w-9"
    >
      <RefreshCw
        className={cn('h-3.5 w-3.5', loading && 'animate-spin')}
        strokeWidth={1.5}
      />
    </button>
  )
}

export function Spin({ className }: { className?: string }) {
  return (
    <Loader2
      className={cn('h-4 w-4 animate-spin text-[var(--x-ash)]', className)}
    />
  )
}

export function Tag({
  tone = 'neutral',
  wrap,
  className,
  children,
  onClick,
  title,
  'aria-label': ariaLabel,
}: {
  tone?: 'neutral' | 'quiet' | 'good' | 'live' | 'danger' | 'warn' | 'accent'
  /**
   * Let the chip wrap. `whitespace-nowrap` is right for a status chip (a
   * two-word status should never stack) and wrong for FREE TEXT, where it
   * defeats `.rampx`'s overflow-wrap:anywhere safety net entirely: a long
   * scraped term in a tag had no break opportunity at all and blew out its
   * container. Pass `wrap` wherever the content is data rather than a
   * member of a known vocabulary.
   */
  wrap?: boolean
  className?: string
  children: ReactNode
  /** A tag that ACTS (filters, drills) renders as a button wearing the
   *  one interactive look: dotted underline at rest, pointer cursor. */
  onClick?: (e: React.MouseEvent) => void
  title?: string
  /**
   * Declared, because this component destructures its props rather than
   * spreading them, and TypeScript does NOT check hyphenated JSX
   * attributes against a component's prop type. An undeclared
   * `aria-label` therefore type-checks clean and is then silently
   * dropped at render: the source reads as labelled and the DOM is not.
   * That had already happened here and on ConfirmBtn.
   */
  'aria-label'?: string
}) {
  const Comp = onClick ? 'button' : 'span'
  return (
    <Comp
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      title={title}
      aria-label={ariaLabel}
      className={cn(
        'relative inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs',
        wrap ? 'max-w-full text-left' : 'whitespace-nowrap',
        tone === 'neutral' &&
          'border-[var(--x-hair)] bg-[var(--x-card)] text-[var(--x-ink)]',
        tone === 'quiet' &&
          'border-[var(--x-hair)] bg-[var(--x-card)] text-[var(--x-slate)]',
        tone === 'good' &&
          'border-[var(--x-good-line)] bg-[var(--x-good-wash)] text-[var(--x-good)]',
        tone === 'live' &&
          'border-[var(--x-good-line)] bg-[var(--x-live-wash)] text-[var(--x-good)]',
        tone === 'danger' &&
          'border-[var(--x-danger-line)] bg-[var(--x-danger-wash)] text-[var(--x-danger)]',
        tone === 'warn' &&
          'border-[var(--x-warn-line)] bg-[var(--x-warn-wash)] text-[var(--x-warn)]',
        tone === 'accent' &&
          'border-[var(--x-accent-line)] bg-[var(--x-accent-wash)] text-[var(--x-accent)]',
        onClick &&
          // A tag that acts is a control, and at py-px it was an 18px-tall
          // one. The box stays tag-sized (it sits in table cells); the
          // pseudo-element extends the HIT area to 24px without moving
          // anything, which is what WCAG 2.5.8 actually asks for.
          `cursor-pointer ${quietLink} transition-opacity after:absolute after:inset-x-0 after:top-1/2 after:h-6 after:-translate-y-1/2 after:content-[''] hover:opacity-80`,
        className,
      )}
    >
      {children}
    </Comp>
  )
}

export function taskTone(
  status: string,
): 'neutral' | 'quiet' | 'good' | 'live' | 'danger' {
  switch (status) {
    case 'running':
    case 'waiting':
    case 'awaiting_batch':
      return 'live'
    case 'failed':
      return 'danger'
    case 'done':
      return 'good'
    default:
      return 'neutral'
  }
}

/** Status tone for AI decision/verdict values, shared by every surface. */
export function statusTone(
  status: string | null | undefined,
): 'good' | 'danger' | 'quiet' {
  switch (status) {
    case 'passed':
      return 'good'
    case 'rejected':
    case 'failed':
      return 'danger'
    default:
      return 'quiet'
  }
}

/** Safe external anchor (always target=_blank + rel), kit-local so the
 * admin never imports site components across the module boundary. */
export function ExtLink({
  href,
  className,
  children,
  title,
}: {
  href: string
  className?: string
  children: ReactNode
  title?: string
}) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={title}
      className={className}
    >
      {children}
    </a>
  )
}
