'use client'

import { useCallback, useEffect, useState } from 'react'
import { COLUMNS, type ColumnKey } from './job-rows'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The reader's own column layout, kept in their browser.
 *
 * The internal board persists layout to the account, because it has one.
 * A public board has no account and should not ask for one to remember a
 * preference, so this lives in a cookie: per list, because a reader who
 * wants Comp on the internships board is not saying anything about the
 * new-grad board. A cookie rather than localStorage because the server
 * reads it, so the first paint already has the reader's columns instead
 * of reflowing the table after hydration.
 *
 * Stored as ORDER plus HIDDEN rather than as a list of visible columns,
 * so a column added to the app later appears for everyone instead of
 * being silently absent from every saved layout.
 */
export interface ColumnPrefs {
  order: ColumnKey[]
  hidden: ColumnKey[]
}

/** `[slug]/page.tsx` reads this cookie by the same name; it cannot import
 *  it from a client module, so the two spellings must move together. */
const columnsCookie = (slug: string) => `job-lists-columns-${slug}`
const LEGACY_KEY = (slug: string) => `job-lists:columns:${slug}`
const ALL = COLUMNS.map((c) => c.key)
const defaults = (): ColumnPrefs => ({ order: [...ALL], hidden: [] })

/**
 * A saved layout, from a cookie the reader controls, so untrusted: an
 * oversized or malformed value is the default layout, and keys this
 * build has never heard of are dropped.
 */
export function parseColumnPrefs(raw: string | null | undefined): ColumnPrefs {
  // Eight keys serialise to well under 300 bytes; anything far past that
  // is not a layout this code wrote.
  if (!raw || raw.length > 1024) return defaults()
  try {
    const saved = JSON.parse(raw) as Partial<Record<keyof ColumnPrefs, unknown>>
    const known = (k: unknown): k is ColumnKey =>
      typeof k === 'string' && (ALL as string[]).includes(k)
    const list = (v: unknown) =>
      Array.isArray(v) ? [...new Set(v.filter(known))] : []
    const order = list(saved?.order)
    return {
      // Anything the saved layout has not heard of goes on the end, so a
      // new column is never invisible to someone with an old layout.
      order: [...order, ...ALL.filter((k) => !order.includes(k))],
      hidden: list(saved?.hidden),
    }
  } catch {
    return defaults()
  }
}

function writeCookie(slug: string, value: ColumnPrefs | null) {
  document.cookie = value
    ? `${columnsCookie(slug)}=${encodeURIComponent(JSON.stringify(value))}; path=${BASE_PATH}/lists; max-age=31536000; samesite=lax`
    : `${columnsCookie(slug)}=; path=${BASE_PATH}/lists; max-age=0; samesite=lax`
}

/** `saved` is the cookie as the server read it, so the server render and
 *  the first client render agree on the reader's own layout. */
export function useColumnPrefs(slug: string, saved?: string) {
  const [prefs, setPrefs] = useState<ColumnPrefs>(() => parseColumnPrefs(saved))

  // One-time move of a layout saved by the localStorage version. Only a
  // reader with no cookie yet pays the single reflow it costs.
  useEffect(() => {
    if (saved) return
    try {
      const legacy = localStorage.getItem(LEGACY_KEY(slug))
      if (!legacy) return
      localStorage.removeItem(LEGACY_KEY(slug))
      const next = parseColumnPrefs(legacy)
      writeCookie(slug, next)
      setPrefs(next)
    } catch {
      // No storage: nothing to migrate.
    }
  }, [slug, saved])

  const save = useCallback(
    (next: ColumnPrefs) => {
      setPrefs(next)
      writeCookie(slug, next)
    },
    [slug],
  )

  const toggle = useCallback(
    (key: ColumnKey) =>
      save({
        ...prefs,
        hidden: prefs.hidden.includes(key)
          ? prefs.hidden.filter((k) => k !== key)
          : [...prefs.hidden, key],
      }),
    [prefs, save],
  )

  const move = useCallback(
    (key: ColumnKey, by: -1 | 1) => {
      const order = [...prefs.order]
      const i = order.indexOf(key)
      const j = i + by
      if (i < 0 || j < 0 || j >= order.length) return
      ;[order[i], order[j]] = [order[j], order[i]]
      save({ ...prefs, order })
    },
    [prefs, save],
  )

  /** Drop `from` where `to` currently sits, which is what a drag means:
   *  the dragged column lands at the target's position and everything
   *  between shuffles, rather than the two swapping places. */
  const reorder = useCallback(
    (from: ColumnKey, to: ColumnKey) => {
      if (from === to) return
      const order = prefs.order.filter((k) => k !== from)
      const at = order.indexOf(to)
      if (at < 0) return
      order.splice(at, 0, from)
      save({ ...prefs, order })
    },
    [prefs, save],
  )

  const reset = useCallback(() => {
    writeCookie(slug, null)
    setPrefs(defaults())
  }, [slug])

  return { prefs, toggle, move, reorder, reset }
}
