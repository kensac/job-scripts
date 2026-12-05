'use client'

/**
 * The search toolbar and every popover control. They share a file because
 * the toolbar's filter panel closes the popovers inside it when it
 * collapses (`PopoverVisibility`).
 */

import * as PopoverPrimitive from '@radix-ui/react-popover'
import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  Check,
  ChevronDown,
  ChevronUp,
  Search,
  SlidersHorizontal,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { fmtInt } from '@/app/admin/lib/format'
import { labelType, Btn, Tag } from './controls'
import { type SortState } from './ledger'

const PopoverVisibility = createContext(true)

function usePopoverState() {
  const visible = useContext(PopoverVisibility)
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const openRef = useRef(false)
  const restoreIfUnowned = () => {
    if (openRef.current) return
    const active = document.activeElement
    if (!active || active === document.body || !document.contains(active))
      triggerRef.current?.focus({ preventScroll: true })
  }
  const changeOpen = (next: boolean) => {
    openRef.current = next
    setOpen(next)
    if (!next) queueMicrotask(restoreIfUnowned)
  }
  const restoreFocus = (event: Event) => {
    // A prior panel's deferred close must not steal focus from a new panel.
    event.preventDefault()
    restoreIfUnowned()
  }
  useEffect(() => {
    if (!visible) {
      openRef.current = false
      setOpen(false)
    }
  }, [visible])
  return {
    open: open && visible,
    setOpen: changeOpen,
    triggerRef,
    restoreFocus,
  }
}

export function Toolbar({
  search,
  onSearch,
  placeholder = 'Search…',
  children,
  filters,
  filterCount = 0,
}: {
  search: string
  onSearch: (v: string) => void
  placeholder?: string
  children?: ReactNode
  filters?: ReactNode
  filterCount?: number
}) {
  const [filtersOpen, setFiltersOpen] = useState(false)
  const filtersId = useId()
  return (
    // Wraps: on a phone the action group drops below the search line
    // instead of clipping off the right edge, where the primary action
    // used to become unreachable at 390px.
    <div className="shrink-0 border-b border-[var(--x-hair)]">
      <div className="flex flex-wrap items-center gap-2 px-3 py-3">
        <span className="flex min-w-0 flex-1 basis-56 items-center gap-2 rounded border border-[var(--x-rule)] bg-[var(--x-card)] px-3 py-2 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[var(--x-accent)]">
          <Search
            className="h-4 w-4 shrink-0 text-[var(--x-ash)]"
            strokeWidth={1.5}
          />
          <input
            aria-label={placeholder}
            placeholder={placeholder}
            value={search}
            onChange={(e) => onSearch(e.target.value)}
            className="min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
        </span>
        <div className="flex max-w-full flex-wrap items-center gap-2">
          {filters && (
            <Btn
              variant="outline"
              aria-expanded={filtersOpen}
              aria-controls={filtersId}
              onClick={() => setFiltersOpen(!filtersOpen)}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
              Filters
              {filterCount > 0 && (
                <span className="tnum rounded bg-[var(--x-wash)] px-1.5">
                  {filterCount}
                </span>
              )}
            </Btn>
          )}
          {children}
        </div>
      </div>
      {filters && (
        <div
          id={filtersId}
          hidden={!filtersOpen}
          className="max-h-[45dvh] overflow-y-auto border-t border-[var(--x-hair)] bg-[var(--x-wash)] px-3 py-3"
        >
          <PopoverVisibility.Provider value={filtersOpen}>
            <div className="flex flex-wrap items-center gap-3">{filters}</div>
          </PopoverVisibility.Provider>
        </div>
      )}
    </div>
  )
}

/**
 * A labelled checkbox row for popover lists: the one sanctioned form of
 * a checkbox outside a table cell, so pages stop hand-rolling the
 * label+input pair. The input itself is styled by admin.css.
 */
export function CheckRow({
  checked,
  onChange,
  children,
  className,
}: {
  checked: boolean
  onChange: (next: boolean) => void
  children: ReactNode
  className?: string
}) {
  return (
    <label
      className={cn(
        'flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-sm text-[var(--x-ink)] hover:bg-[var(--x-wash)]',
        className,
      )}
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      {children}
    </label>
  )
}

/**
 * The keyboard half of a listbox popover.
 *
 * `Menu` and `MultiMenu` are the most-used custom controls in either app
 * and had no key handling whatsoever: a popover you could open with the
 * keyboard, and then not move inside, choose from, or close. They already
 * declared `aria-haspopup="listbox"` and `role="option"`, so they were
 * announcing a contract they did not implement.
 *
 * Focus stays on the listbox (or its filter input) and the active option is tracked with
 * `aria-activedescendant`, which is the pattern that lets you type to
 * filter and arrow through the results without focus fighting the input.
 */
function useListboxKeys({
  open,
  setOpen,
  count,
  onPick,
}: {
  open: boolean
  setOpen: (v: boolean) => void
  count: number
  onPick: (index: number) => void
}) {
  const listId = useId()
  const [active, setActive] = useState(0)
  useEffect(() => {
    if (!open) setActive(0)
  }, [open])
  // A filter that shortens the list must not leave the highlight past its
  // end, pointing at nothing.
  useEffect(() => {
    setActive((a) => (a >= count ? Math.max(0, count - 1) : a))
  }, [count])
  const optionId = (i: number) => `${listId}-opt-${i}`
  const onOpenAutoFocus = (event: Event) => {
    event.preventDefault()
    const panel = document.getElementById(listId)
    const search = panel?.querySelector<HTMLInputElement>(
      'input:not([type="checkbox"])',
    )
    const target = search ?? panel
    target?.focus({ preventScroll: true })
  }
  useEffect(() => {
    if (!open) return
    const el = document.getElementById(optionId(active))
    el?.scrollIntoView({ block: 'nearest' })
  })
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
        if (e.key === ' ' && (e.target as HTMLElement).tagName === 'INPUT')
          return
        e.preventDefault()
        setOpen(true)
      }
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      setOpen(false)
      return
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (count === 0) return
      setActive((a) => (a + (e.key === 'ArrowDown' ? 1 : -1) + count) % count)
      return
    }
    if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault()
      setActive(e.key === 'Home' ? 0 : Math.max(0, count - 1))
      return
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      if (count > 0) onPick(active)
    }
  }
  const activeId = count > 0 ? optionId(active) : undefined
  return {
    listId,
    active,
    activeId,
    setActive,
    optionId,
    onKeyDown,
    onOpenAutoFocus,
  }
}

type ListboxKeys = ReturnType<typeof useListboxKeys>

/** Where every menu panel opens: below the trigger, right edges aligned,
 *  moved by Radix when the viewport has no room. */
const PANEL_PLACEMENT = {
  side: 'bottom',
  align: 'end',
  sideOffset: 4,
  collisionPadding: 8,
} as const

/** The trigger `Popover`, `Menu` and `MultiMenu` share. `active` is an
 *  open panel or a held value: the trigger then reads as set. */
function MenuTrigger({
  active,
  className,
  children,
  ...props
}: React.ComponentProps<'button'> & { active: boolean }) {
  return (
    <PopoverPrimitive.Trigger asChild>
      <button
        type="button"
        className={cn(
          'flex h-8 items-center gap-1.5 rounded border px-2 text-sm transition-colors duration-200 [@media(hover:none)]:h-9',
          active
            ? 'border-[var(--x-ink)]/30 bg-[var(--x-wash)] text-[var(--x-ink)]'
            : 'border-[var(--x-rule)] text-[var(--x-slate)] hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)]',
          className,
        )}
        {...props}
      >
        {children}
        <ChevronDown className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />
      </button>
    </PopoverPrimitive.Trigger>
  )
}

/**
 * A popover with arbitrary content: trigger, panel, outside-click close,
 * Escape, focus return, and viewport collision handling supplied by Radix.
 *
 * `Menu` and `MultiMenu` use the same Radix anchoring and dismissal layer,
 * while keeping their listbox-specific keyboard and selection behavior.
 */
export function Popover({
  label,
  children,
  className,
  panelClassName,
}: {
  /** The trigger's text. */
  label: ReactNode
  /** Rendered inside the panel; receives a close callback. */
  children: (close: () => void) => ReactNode
  className?: string
  panelClassName?: string
}) {
  const { open, setOpen, triggerRef, restoreFocus } = usePopoverState()
  return (
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <div className={cn('relative inline-block', className)}>
        <MenuTrigger
          ref={triggerRef}
          active={open}
          aria-haspopup="dialog"
          className="cursor-pointer"
        >
          {label}
        </MenuTrigger>
        <PopoverPrimitive.Portal>
          <PopoverPrimitive.Content
            onCloseAutoFocus={restoreFocus}
            {...PANEL_PLACEMENT}
            className={cn(
              'rampx z-[70] max-h-none w-max max-w-[min(88vw,22rem)] overflow-y-auto rounded-md border border-[var(--x-hair)] bg-[var(--x-card)] p-1.5 outline-none',
              panelClassName,
            )}
            style={{
              maxHeight:
                'min(20rem, var(--radix-popover-content-available-height, 20rem))',
            }}
          >
            {children(() => setOpen(false))}
          </PopoverPrimitive.Content>
        </PopoverPrimitive.Portal>
      </div>
    </PopoverPrimitive.Root>
  )
}

/**
 * The trigger and panel `Menu` and `MultiMenu` share. The caller supplies
 * the rows; this owns the listbox roles, keyboard wiring, the group label
 * and the panel's size.
 */
function ListboxPopover({
  popover,
  keys,
  held,
  triggerText,
  name,
  label,
  className,
  multiselectable,
  children,
}: {
  popover: ReturnType<typeof usePopoverState>
  keys: ListboxKeys
  /** A value is chosen: the trigger reads as set. */
  held: boolean
  triggerText: ReactNode
  /** The listbox's accessible name. */
  name: string
  label?: string
  className?: string
  multiselectable?: boolean
  children: ReactNode
}) {
  const { open, setOpen, triggerRef, restoreFocus } = popover
  return (
    // inline-block keeps the trigger's intrinsic width. The panel is
    // portaled, so an overflow ancestor cannot clip it.
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <div className={cn('relative inline-block', className)}>
        <MenuTrigger
          ref={triggerRef}
          active={held}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={open ? keys.listId : undefined}
          onKeyDown={keys.onKeyDown}
        >
          <span className="max-w-40 truncate">{triggerText}</span>
        </MenuTrigger>
        <PopoverPrimitive.Portal>
          {/* Capped and not nowrap: long server labels wrap inside a
              bounded panel instead of widening the viewport. */}
          <PopoverPrimitive.Content
            onCloseAutoFocus={restoreFocus}
            id={keys.listId}
            role="listbox"
            aria-label={name}
            tabIndex={-1}
            onOpenAutoFocus={keys.onOpenAutoFocus}
            onKeyDown={keys.onKeyDown}
            aria-activedescendant={keys.activeId}
            aria-multiselectable={multiselectable}
            {...PANEL_PLACEMENT}
            className="rampx z-[70] max-h-72 w-max max-w-[min(88vw,26rem)] min-w-44 overflow-y-auto rounded-md border border-[var(--x-hair)] bg-[var(--x-card)] py-1 outline-none"
            style={{
              maxHeight:
                'min(18rem, var(--radix-popover-content-available-height, 18rem))',
            }}
          >
            {label && (
              <div className={cn('px-3 pt-1.5 pb-1', labelType)}>{label}</div>
            )}
            {children}
          </PopoverPrimitive.Content>
        </PopoverPrimitive.Portal>
      </div>
    </PopoverPrimitive.Root>
  )
}

type MenuOption = { value: string; label: string }

/** Options lists come from the server and can repeat a value; the first
 *  of each wins. */
function uniqueByValue(options: MenuOption[]): MenuOption[] {
  const seen = new Set<string>()
  return options.filter((o) => {
    if (seen.has(o.value)) return false
    seen.add(o.value)
    return true
  })
}

/** The type-to-filter query, cleared whenever the panel closes. */
function useFilterQuery(open: boolean) {
  const [query, setQuery] = useState('')
  useEffect(() => {
    if (!open) setQuery('')
  }, [open])
  return { query, setQuery, needle: query.trim().toLowerCase() }
}

function matchesFilter(o: MenuOption, needle: string): boolean {
  return (
    needle === '' ||
    o.label.toLowerCase().includes(needle) ||
    o.value.toLowerCase().includes(needle)
  )
}

/** Most options a menu panel mounts at once; type-to-filter reaches the
 *  rest. High enough that no plausible non-catalog list ever hits it. */
const MENU_RENDER_CAP = 120

/**
 * The rows a listbox mounts: at most MENU_RENDER_CAP, and how many the cap
 * hides. A 751-option catalog used to mount 751 buttons on first open; the
 * panel scrolls about nine rows anyway, and past the cap a footer row says
 * how much the filter is hiding.
 */
function capRows<T>(rows: T[]): { shown: T[]; hiddenCount: number } {
  return {
    shown: rows.slice(0, MENU_RENDER_CAP),
    hiddenCount: Math.max(0, rows.length - MENU_RENDER_CAP),
  }
}

/** Above this many options a menu shows its filter row unless told not to. */
const SEARCHABLE_ABOVE = 12

/** The type-to-filter row pinned to the top of a listbox panel. */
function ListboxFilter({
  name,
  keys,
  open,
  value,
  onChange,
  autoFocus,
}: {
  name: string
  keys: ListboxKeys
  open: boolean
  value: string
  onChange: (q: string) => void
  autoFocus: boolean
}) {
  return (
    <div className="sticky top-0 z-10 border-b border-[var(--x-hair)] bg-[var(--x-card)] px-2 py-1.5">
      <input
        aria-label={`Filter ${name}`}
        role="combobox"
        aria-expanded={open}
        aria-controls={keys.listId}
        aria-activedescendant={keys.activeId}
        placeholder="Type to filter…"
        value={value}
        autoFocus={autoFocus}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded bg-[var(--x-wash)] px-2 py-1 text-sm outline-none"
      />
    </div>
  )
}

function HiddenRowsNote({ count }: { count: number }) {
  if (count === 0) return null
  return (
    <div className="px-3 py-1.5 text-xs text-[var(--x-ash)]">
      {fmtInt(count)} more; type to narrow.
    </div>
  )
}

export function Menu({
  value,
  onChange,
  options,
  placeholder = 'All',
  label,
  className,
  required,
  searchable,
}: {
  value: string | null
  onChange: (v: string | null) => void
  options: MenuOption[]
  placeholder?: string
  /** Uppercase group label at the top of the open panel. */
  label?: string
  className?: string
  /**
   * No clear row: for selects that always hold a real value the prepended
   * placeholder row would duplicate an option (the "repeated options" bug).
   */
  required?: boolean
  /**
   * Type-to-filter row at the top of the panel. Defaults to ON above a
   * dozen options: a 751-entry scroll strip is not a select, and the
   * caller nearest the data should not have to remember to ask.
   */
  searchable?: boolean
}) {
  const popover = usePopoverState()
  const { open, setOpen } = popover
  const { query, setQuery, needle } = useFilterQuery(open)

  const current =
    value === null
      ? placeholder
      : (options.find((o) => o.value === value)?.label ?? value)

  const { shown, hiddenCount } = capRows(
    uniqueByValue(
      required ? options : [{ value: '', label: placeholder }, ...options],
    )
      // The clear row survives every filter: the way back to "everything"
      // must not depend on what was typed.
      .filter((o) => o.value === '' || matchesFilter(o, needle)),
  )
  const pick = (i: number) => {
    const o = shown[i]
    if (!o) return
    onChange(o.value || null)
    setOpen(false)
  }
  const keys = useListboxKeys({
    open,
    setOpen,
    count: shown.length,
    onPick: pick,
  })
  const name = label ?? placeholder

  return (
    <ListboxPopover
      popover={popover}
      keys={keys}
      held={value !== null}
      triggerText={current}
      name={name}
      label={label}
      className={className}
    >
      {(searchable ?? options.length > SEARCHABLE_ABOVE) && (
        <ListboxFilter
          name={name}
          keys={keys}
          open={open}
          value={query}
          onChange={setQuery}
          autoFocus
        />
      )}
      {shown.map((o, i) => {
        const selected = (value ?? '') === o.value
        return (
          <button
            key={o.value || '(all)'}
            id={keys.optionId(i)}
            type="button"
            role="option"
            aria-selected={selected}
            onMouseEnter={() => keys.setActive(i)}
            onClick={() => pick(i)}
            className={cn(
              'flex w-full items-start gap-2 px-3 py-1.5 text-left text-sm text-[var(--x-ink)] hover:bg-[var(--x-wash)]',
              keys.active === i && 'bg-[var(--x-wash)]',
            )}
          >
            <span className="mt-0.5 w-3.5 shrink-0">
              {selected && (
                <Check
                  className="h-3.5 w-3.5 text-[var(--x-accent)]"
                  strokeWidth={2}
                />
              )}
            </span>
            {o.label}
          </button>
        )
      })}
      <HiddenRowsNote count={hiddenCount} />
    </ListboxPopover>
  )
}

/**
 * Checkbox multi-select in the Menu's clothes: same trigger, same popover,
 * same collision flip. Empty selection means "all".
 */
export function MultiMenu({
  values,
  onChange,
  options,
  placeholder = 'All',
  label,
  className,
  presets,
  searchable,
  summary,
  held,
}: {
  values: string[]
  onChange: (v: string[]) => void
  options: MenuOption[]
  placeholder?: string
  label?: string
  className?: string
  /** Trigger text and active look, when the checked values are not the
   *  filter (IncludeExcludeMenu: everything checked means no filter). */
  summary?: string
  held?: boolean
  /**
   * Named selections (a bundle, a format) offered as one-click chips at
   * the top of the panel; clicking one REPLACES the selection with the
   * preset's values, filtered to the option vocabulary. Scrolling 751
   * checkboxes to select the 22 quant boards is not selecting.
   */
  presets?: Array<{ label: string; values: string[] }>
  /** Type-to-filter row; defaults to ON above a dozen options. */
  searchable?: boolean
}) {
  const popover = usePopoverState()
  const { open, setOpen } = popover
  const { query, setQuery, needle } = useFilterQuery(open)

  const rows = uniqueByValue(options)
  const { shown, hiddenCount } = capRows(
    rows.filter((o) => matchesFilter(o, needle)),
  )
  const toggle = (i: number) => {
    const o = shown[i]
    if (!o) return
    onChange(
      values.includes(o.value)
        ? values.filter((v) => v !== o.value)
        : [...values, o.value],
    )
  }
  // Enter TOGGLES here and leaves the panel open, because the whole point
  // of a multi-select is picking several without reopening it each time.
  const keys = useListboxKeys({
    open,
    setOpen,
    count: shown.length,
    onPick: toggle,
  })
  const name = label ?? placeholder
  const hasPresets = presets !== undefined && presets.length > 0

  let triggerText: string
  if (summary !== undefined) triggerText = summary
  else if (values.length === 0) triggerText = placeholder
  else if (values.length === 1)
    triggerText = rows.find((o) => o.value === values[0])?.label ?? values[0]
  else triggerText = `${name} (${values.length})`

  return (
    <ListboxPopover
      popover={popover}
      keys={keys}
      held={held ?? values.length > 0}
      triggerText={triggerText}
      name={name}
      label={label}
      className={className}
      multiselectable
    >
      {hasPresets && (
        <div className="flex max-w-80 flex-wrap gap-1.5 border-b border-[var(--x-hair)] px-3 py-2 whitespace-normal">
          {presets.map((p) => (
            <Tag
              key={p.label}
              tone="quiet"
              wrap
              onClick={() => {
                const optionSet = new Set(rows.map((o) => o.value))
                onChange(p.values.filter((v) => optionSet.has(v)))
              }}
            >
              {p.label}
            </Tag>
          ))}
        </div>
      )}
      {(searchable ?? rows.length > SEARCHABLE_ABOVE) && (
        <ListboxFilter
          name={name}
          keys={keys}
          open={open}
          value={query}
          onChange={setQuery}
          autoFocus={!hasPresets}
        />
      )}
      {shown.map((o, i) => {
        const selected = values.includes(o.value)
        return (
          <label
            key={o.value}
            id={keys.optionId(i)}
            role="option"
            aria-selected={selected}
            onMouseEnter={() => keys.setActive(i)}
            className={cn(
              'flex cursor-pointer items-start gap-2 px-3 py-1.5 text-sm text-[var(--x-ink)] hover:bg-[var(--x-wash)]',
              keys.active === i && 'bg-[var(--x-wash)]',
            )}
          >
            <input
              type="checkbox"
              checked={selected}
              onChange={() => toggle(i)}
            />
            {o.label}
          </label>
        )
      })}
      <HiddenRowsNote count={hiddenCount} />
      {values.length > 0 && (
        <button
          type="button"
          className="w-full px-3 py-1.5 text-left text-xs text-[var(--x-slate)] hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)]"
          onClick={() => onChange([])}
        >
          Clear selection
        </button>
      )}
    </ListboxPopover>
  )
}

/**
 * A set-shaped filter whose endpoint may not take a list yet. `multi` is
 * learned from the response (an API that accepts comma lists echoes
 * `filters`, even as `{}`): with it this is the MultiMenu, without it the
 * same values drive a single Menu, so an older API is never sent "a,b"
 * and made to read it as one literal value. Every filter that is a set
 * renders through this or MultiMenu directly (Kanishk: standardised).
 */
export function SetFilter({
  multi,
  values,
  onChange,
  options,
  placeholder,
  label,
  className,
}: {
  multi: boolean
  values: string[]
  onChange: (v: string[]) => void
  options: MenuOption[]
  placeholder?: string
  label?: string
  className?: string
}) {
  if (multi) {
    return (
      <MultiMenu
        values={values}
        onChange={onChange}
        options={options}
        placeholder={placeholder}
        label={label}
        className={className}
      />
    )
  }
  return (
    <Menu
      value={values[0] ?? null}
      onChange={(v) => onChange(v === null ? [] : [v])}
      options={options}
      placeholder={placeholder}
      label={label}
      className={className}
    />
  )
}

/**
 * A sort stack: keys in priority order, each tap-flippable and removable,
 * with a Menu to append the next key. For server-side multi-column
 * sorting; render it only when the API's response echoes `sorts` (the
 * proof the deployment accepts a comma-separated sort), per the standing
 * presence rule. Chips number themselves because priority IS the
 * information; a bare list of keys would hide the one thing that
 * distinguishes this from three separate sorts.
 */
export function SortStack({
  value,
  options,
  onChange,
  label = 'Sort by',
}: {
  value: SortState[]
  options: MenuOption[]
  onChange: (next: SortState[]) => void
  label?: string
}) {
  const labelOf = (key: string) =>
    options.find((o) => o.value === key)?.label ?? key
  const remaining = options.filter((o) => !value.some((s) => s.key === o.value))
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {value.map((s, i) => (
        <span
          key={s.key}
          className="flex items-center gap-1 rounded border border-[var(--x-hair)] bg-[var(--x-wash)] px-1.5 py-0.5 text-xs text-[var(--x-ink)]"
        >
          <span className="text-[var(--x-ash)] tabular-nums">{i + 1}.</span>
          <button
            type="button"
            title={`Flip to ${s.dir === 'asc' ? 'descending' : 'ascending'}`}
            className="flex items-center gap-0.5"
            onClick={() =>
              onChange(
                value.map((x, j) =>
                  j === i ? { ...x, dir: x.dir === 'asc' ? 'desc' : 'asc' } : x,
                ),
              )
            }
          >
            {labelOf(s.key)}
            {s.dir === 'asc' ? (
              <ChevronUp className="h-3 w-3" strokeWidth={1.5} />
            ) : (
              <ChevronDown className="h-3 w-3" strokeWidth={1.5} />
            )}
          </button>
          <button
            type="button"
            aria-label={`Stop sorting by ${labelOf(s.key)}`}
            // A 24px target (WCAG 2.5.8) that the negative margins keep
            // from growing the chip; the glyph alone was 7px wide.
            className="-my-1 -mr-1 flex h-6 w-6 items-center justify-center text-[var(--x-ash)] hover:text-[var(--x-danger)]"
            onClick={() => onChange(value.filter((_, j) => j !== i))}
          >
            ×
          </button>
        </span>
      ))}
      {remaining.length > 0 && (
        <Menu
          value={null}
          onChange={(v) =>
            v !== null && onChange([...value, { key: v, dir: 'desc' }])
          }
          placeholder={value.length === 0 ? label : 'then by…'}
          label={label}
          options={remaining}
        />
      )}
    </span>
  )
}

/**
 * One field's include and exclude picks as one checklist. Every value
 * starts checked, which is no filter. Unchecking values excludes them;
 * "Select none" and then checking values includes only those. The filter
 * stores whichever list is shorter, so a few picks out of hundreds are an
 * include and a few drops are an exclude.
 */
export function IncludeExcludeMenu({
  label,
  anyText,
  options,
  include,
  exclude,
  onChange,
  labelOf = (v) => v,
}: {
  label: string
  anyText: string
  /** Every value the field can take; labels may carry counts. */
  options: MenuOption[]
  include: string[]
  exclude: string[]
  onChange: (include: string[], exclude: string[]) => void
  labelOf?: (value: string) => string
}) {
  // "Select none" is a moment, not a filter: nothing is stored until the
  // first value is checked.
  const [picking, setPicking] = useState(false)
  const all = options.map((o) => o.value)
  const checked = picking
    ? []
    : include.length > 0
      ? include
      : all.filter((v) => !exclude.includes(v))
  const apply = (next: string[]) => {
    setPicking(next.length === 0)
    if (next.length === 0 || next.length === all.length) onChange([], [])
    else if (next.length * 2 <= all.length) onChange(next, [])
    else
      onChange(
        [],
        all.filter((v) => !next.includes(v)),
      )
  }
  let summary = anyText
  if (picking) summary = `${label}: none picked`
  else if (include.length === 1) summary = labelOf(include[0])
  else if (include.length > 1) summary = `${label} (${include.length})`
  else if (exclude.length === 1) summary = `Not ${labelOf(exclude[0])}`
  else if (exclude.length > 1) summary = `${label}: all but ${exclude.length}`
  return (
    <MultiMenu
      values={checked}
      onChange={apply}
      label={label}
      options={options}
      searchable
      summary={summary}
      held={include.length > 0 || exclude.length > 0}
      presets={[
        { label: 'Select all', values: all },
        { label: 'Select none', values: [] },
      ]}
    />
  )
}
