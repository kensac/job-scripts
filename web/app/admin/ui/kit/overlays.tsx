'use client'

/**
 * Drawer and Modal, with the focus handling and Escape stacking they
 * share.
 */

import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { cn } from '@/lib/utils'

const TABBABLE =
  'a[href],button:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])'

/**
 * Move focus INTO an overlay when it opens, and back where it came from
 * when it closes.
 *
 * This mattered the moment ledger rows became keyboard-operable: pressing
 * Enter on a row opens its drawer, and without this the caret stays on
 * the row BEHIND the backdrop, so the thing that just opened is reachable
 * only by tabbing through the whole page under it, and closing leaves the
 * caret at the top of the document. Escape already worked; arriving did
 * not.
 *
 * Tab and Shift+Tab wrap inside the panel. Both overlays say
 * aria-modal, and without the wrap a keyboard user tabbed straight out
 * of the drawer into the dimmed page behind it, where the controls they
 * reached could not be seen. Only the panel that owns the focused
 * element wraps, so a Modal opened inside a Drawer holds its own focus,
 * and a portaled menu or popover (outside the panel's DOM) is left alone.
 */
function useReturnFocus(
  open: boolean,
  panel: React.RefObject<HTMLElement | null>,
) {
  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    const node = panel.current
    node?.focus({ preventScroll: true })
    const wrapTab = (e: KeyboardEvent) => {
      if (e.key !== 'Tab' || e.defaultPrevented || !node) return
      const owner = (e.target as Element | null)?.closest('[role="dialog"]')
      if (owner !== node) return
      const items = Array.from(
        node.querySelectorAll<HTMLElement>(TABBABLE),
      ).filter(
        (el) =>
          el.closest('[role="dialog"]') === node &&
          el.getClientRects().length > 0,
      )
      const first = items[0]
      const last = items[items.length - 1]
      const at = document.activeElement
      if (!first || !last) {
        e.preventDefault()
      } else if (e.shiftKey && (at === first || at === node)) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && at === last) {
        e.preventDefault()
        first.focus()
      }
    }
    node?.addEventListener('keydown', wrapTab)
    return () => {
      node?.removeEventListener('keydown', wrapTab)
      // Only if the caller did not already move focus somewhere
      // deliberate (a toast action, the next row in a queue).
      if (
        document.activeElement === document.body ||
        document.activeElement === null
      ) {
        previous?.focus?.({ preventScroll: true })
      }
    }
  }, [open, panel])
}

type DialogLayerKind = 'drawer' | 'modal'

type DialogLayer = {
  kind: DialogLayerKind
  order: number
  onClose: () => void
}

const dialogLayers = new Map<symbol, DialogLayer>()

let nextDialogOrder = 0

let dialogEscapeListening = false

function dialogLayerRank(kind: DialogLayerKind): number {
  return kind === 'modal' ? 2 : 1
}

function topDialogLayer(): [symbol, DialogLayer] | null {
  let top: [symbol, DialogLayer] | null = null
  for (const entry of dialogLayers.entries()) {
    if (
      !top ||
      dialogLayerRank(entry[1].kind) > dialogLayerRank(top[1].kind) ||
      (entry[1].kind === top[1].kind && entry[1].order > top[1].order)
    ) {
      top = entry
    }
  }
  return top
}

function onDialogEscape(e: KeyboardEvent) {
  if (e.key !== 'Escape' || e.defaultPrevented) return
  const top = topDialogLayer()
  if (!top) return
  e.preventDefault()
  top[1].onClose()
}

/**
 * Registers an open overlay so Escape closes only the topmost one, and
 * returns its stacking depth. One dim per screen: when overlays stack (the
 * match picker's Modal over the pipeline Drawer), compounding two 30%
 * backdrops reads as a hazy "blur" and makes the stacked case look unlike
 * every single overlay, so only depth 1 dims. The deeper overlay still
 * blocks clicks; it just adds no second dim.
 */
function useDialogLayer(
  open: boolean,
  kind: DialogLayerKind,
  onClose: () => void,
): number {
  const token = useRef(Symbol())
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  const [depth, setDepth] = useState(0)

  useEffect(() => {
    if (!open) {
      setDepth(0)
      return
    }
    const entry: DialogLayer = {
      kind,
      order: ++nextDialogOrder,
      onClose: () => closeRef.current(),
    }
    const layerToken = token.current
    dialogLayers.set(layerToken, entry)
    setDepth(dialogLayers.size)
    if (!dialogEscapeListening) {
      window.addEventListener('keydown', onDialogEscape)
      dialogEscapeListening = true
    }
    return () => {
      dialogLayers.delete(layerToken)
      setDepth(0)
      if (dialogLayers.size === 0 && dialogEscapeListening) {
        window.removeEventListener('keydown', onDialogEscape)
        dialogEscapeListening = false
      }
    }
  }, [kind, open])
  return depth
}

/** The title row both overlays share: the dialog's name and its close X. */
function DialogHead({
  titleId,
  title,
  onClose,
}: {
  titleId: string
  title: ReactNode
  onClose: () => void
}) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-[var(--x-hair)] px-5 py-3">
      {/* The dialog's name. Both overlays declared role="dialog"
          aria-modal and then pointed at nothing, so each one opened as
          an unnamed dialog, which undercuts the focus management that
          puts you inside it. */}
      <div id={titleId} className="min-w-0">
        {title}
      </div>
      <button
        onClick={onClose}
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded text-[var(--x-slate)] transition-colors hover:bg-[var(--x-wash)]"
        aria-label="Close"
      >
        <X className="h-4 w-4" strokeWidth={1.5} />
      </button>
    </div>
  )
}

const DRAWER_WIDTH_KEY = 'rampx-drawer-w'

const DRAWER_MIN = 400

/**
 * Right-hand slide-over for row drill-downs. Esc and backdrop close it.
 * Deliberately CSS-animated with the RESTING state on screen: JS-driven
 * springs freeze when Chrome throttles rAF (occluded windows, background
 * tabs), which left the old motion version stuck fully offscreen while
 * "open". If the entrance animation cannot run, the drawer simply appears.
 */
export function Drawer({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean
  onClose: () => void
  title: ReactNode
  children: ReactNode
}) {
  const titleId = useId()
  const panel = useRef<HTMLDivElement>(null)
  useReturnFocus(open, panel)
  const depth = useDialogLayer(open, 'drawer', onClose)
  const [width, setWidth] = useState<number | null>(null)
  useEffect(() => {
    try {
      const w = Number(localStorage.getItem(DRAWER_WIDTH_KEY))
      if (w >= DRAWER_MIN) setWidth(w)
    } catch {
      // No storage: the default width applies.
    }
  }, [])
  // The left edge drags. A drawer is where the record is read, and on a
  // wide monitor a fixed 672px column beside 1,000px of dimmed page was
  // the width nobody wanted; the choice is remembered across drawers.
  const startResize = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    const startX = e.clientX
    const aside = e.currentTarget.parentElement as HTMLElement | null
    const startW = aside?.getBoundingClientRect().width ?? 672
    let next = startW
    const move = (ev: PointerEvent) => {
      next = Math.min(
        Math.round(window.innerWidth * 0.92),
        Math.max(DRAWER_MIN, Math.round(startW + (startX - ev.clientX))),
      )
      setWidth(next)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      try {
        localStorage.setItem(DRAWER_WIDTH_KEY, String(next))
      } catch {
        // Not persisted; the drawer keeps it for this page.
      }
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  if (!open) return null
  return (
    <>
      <div
        className={cn(
          'rampx-fade-in fixed inset-0 z-50',
          depth <= 1 && 'bg-black/30',
        )}
        onClick={onClose}
      />
      {/* A div, not an <aside>: <aside> may not take role="dialog". */}
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        style={
          width !== null
            ? ({ '--drawer-w': `${width}px` } as React.CSSProperties)
            : undefined
        }
        className={cn(
          'rampx rampx-drawer-in fixed top-0 right-0 z-50 flex h-full w-full flex-col border-l border-[var(--x-hair)] !bg-[var(--x-card)] focus:outline-none',
          width !== null
            ? 'md:w-[var(--drawer-w)] md:max-w-[92vw]'
            : 'max-w-2xl 2xl:max-w-3xl',
        )}
      >
        <div
          onPointerDown={startResize}
          aria-hidden
          className="absolute inset-y-0 left-0 hidden w-1.5 cursor-col-resize transition-colors hover:bg-[var(--x-accent-line)] md:block"
        />
        <DialogHead titleId={titleId} title={title} onClose={onClose} />
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </>
  )
}

/**
 * Centred modal for DECISION surfaces: "choose which of these is correct"
 * wants the reader's whole attention, where Drawer is for "here is the
 * record" beside the thing it details. Stacks above Drawer by design
 * (z-60 over the drawer's z-50), because its one shipping use is invoked
 * from inside one. Same interaction contract as Drawer - Escape and
 * backdrop close, title row with an X - and the same animation law:
 * resting state fully on screen, keyframes decorate only.
 */
export function Modal({
  open,
  onClose,
  title,
  children,
  footer,
  className,
}: {
  open: boolean
  onClose: () => void
  title: ReactNode
  children: ReactNode
  /** Pinned action row (one primary, per the action-hierarchy law). */
  footer?: ReactNode
  /** Width override; defaults to max-w-2xl. */
  className?: string
}) {
  const titleId = useId()
  const panel = useRef<HTMLDivElement>(null)
  useReturnFocus(open, panel)
  const depth = useDialogLayer(open, 'modal', onClose)
  if (!open) return null
  return (
    /* NOT .rampx on this element. That class paints background-color:
       var(--x-canvas), so putting it on a full-viewport container made the
       modal repaint the whole screen opaque and then dim its own paint -
       the page was not behind the overlay, it was covered by it. The tokens
       the subtree needs live on the dialog panel below, which is bounded and
       overrides the paint with --x-card anyway. */
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-4">
      <div
        className={cn(
          'rampx-fade-in absolute inset-0',
          depth <= 1 && 'bg-black/30',
        )}
        onClick={onClose}
      />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn(
          'rampx rampx-pop-in relative flex max-h-[85dvh] w-full max-w-2xl flex-col rounded-lg border border-[var(--x-hair)] !bg-[var(--x-card)] focus:outline-none',
          className,
        )}
      >
        <DialogHead titleId={titleId} title={title} onClose={onClose} />
        <div className="min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
        {footer && (
          <div className="flex items-center justify-end gap-2 border-t border-[var(--x-hair)] px-5 py-3">
            {footer}
          </div>
        )}
      </div>
    </div>
  )
}
