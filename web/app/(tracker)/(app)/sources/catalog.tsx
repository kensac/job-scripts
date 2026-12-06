'use client'

import { useMemo, useState } from 'react'
import {
  LoadState,
  Btn,
  EmptyText,
  Panel,
  Skeleton,
  Toolbar,
} from '@/app/admin/ui/kit'
import { humanize } from '@/app/admin/lib/format'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import type { JobSource } from '@/lib/jobs/tracker/types'
import { BundleSection, type Section } from './section'
import type { Subscriptions } from './use-subscriptions'

/** Does a source answer this search? Matched on everything a row shows -
 *  including the HUMANIZED kind, because the row displays "Job board"
 *  and a search field where typing what you can see finds nothing is
 *  broken in the way that teaches people not to search. */
function matches(s: JobSource, q: string): boolean {
  return (
    s.name.toLowerCase().includes(q) ||
    s.description.toLowerCase().includes(q) ||
    (s.company?.toLowerCase().includes(q) ?? false) ||
    (s.kind?.toLowerCase().includes(q) ?? false) ||
    (s.kind ? humanize(s.kind).toLowerCase().includes(q) : false)
  )
}

/** The catalog panel: search across every bundle, then one collapsible
 *  section per bundle. */
export function SourceCatalog({
  sources,
  loadFailed,
  groups,
  groupsFailed,
  bundleBusy,
  load,
  setEnabled,
  applyGroup,
  bundleOff,
  enabledCount,
}: Subscriptions & { enabledCount: number }) {
  const [search, setSearch] = useState('')
  // A 751-row catalog re-filtered per keystroke, twice (the render and
  // the no-results check), was the audit's benchmark of waste.
  const debouncedSearch = useDebouncedValue(search, 250)
  const [open, setOpen] = useState<Set<string>>(new Set())

  /**
   * The sections: one per bundle, in the server's order, then everything
   * belonging to no bundle. A source in two bundles appears in both,
   * because a section is a view of membership, not a partition; its one
   * switch state follows it everywhere.
   */
  const sections = useMemo<Section[]>(() => {
    if (sources === null) return []
    const byName = new Map(sources.map((s) => [s.name, s]))
    const inAnyBundle = new Set<string>()
    const out: Section[] = []
    for (const g of groups) {
      const members = g.members
        .map((m) => byName.get(m))
        .filter((s): s is JobSource => s !== undefined)
      for (const m of members) inAnyBundle.add(m.name)
      if (members.length > 0) {
        out.push({
          key: `b:${g.name}`,
          title: g.name,
          description: g.description || null,
          bundle: g,
          members,
        })
      }
    }
    const rest = sources.filter((s) => !inAnyBundle.has(s.name))
    if (rest.length > 0) {
      out.push({
        key: 'rest',
        title:
          groups.length > 0
            ? 'Not in any bundle'
            : groupsFailed
              ? 'All sources (bundles unavailable)'
              : 'All sources',
        description: null,
        bundle: null,
        members: rest,
      })
    }
    return out
  }, [sources, groups, groupsFailed])

  const q = debouncedSearch.trim().toLowerCase()
  // One filter pass, shared by the section renders and the no-results
  // check below.
  const matchedBySection = useMemo(
    () =>
      new Map(
        sections.map((sec) => [
          sec.key,
          q === '' ? sec.members : sec.members.filter((s) => matches(s, q)),
        ]),
      ),
    [sections, q],
  )
  const nothingMatches =
    q !== '' && [...matchedBySection.values()].every((v) => v.length === 0)

  const toggleOpen = (key: string) =>
    setOpen((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })

  return (
    <Panel flush>
      <Toolbar
        search={search}
        onSearch={setSearch}
        placeholder="Search sources by name or company…"
      />

      {loadFailed && (
        <div className="flex flex-wrap items-center gap-3 p-4">
          <LoadState state="error" noun="sources" />
          {/* The retry the error sentence promises: after a failed
              write the refs are frozen until a reload succeeds, and
              without this control nothing ever retried. */}
          <Btn variant="outline" onClick={load}>
            Retry
          </Btn>
        </div>
      )}
      {!loadFailed && sources === null && (
        <div>
          {/* Shaped like a collapsed section: name line, description
              line, same padding and rule. */}
          {Array.from({ length: 6 }).map((_, i) => (
            <div
              key={i}
              className="border-b border-[var(--x-hair)] px-4 py-3 last:border-0"
            >
              <div className="flex h-5 items-center pl-[22px]">
                <Skeleton className="h-3 w-40" />
              </div>
              <div className="flex h-4 items-center pl-[22px]">
                <Skeleton className="h-2.5 w-72 max-w-full" />
              </div>
            </div>
          ))}
        </div>
      )}

      {groupsFailed && !loadFailed && sources !== null && (
        <p className="border-b border-[var(--x-hair)] px-4 py-2 text-xs text-[var(--x-slate)]">
          Could not load the bundles, so sources are shown ungrouped and the
          bundle switches are unavailable; try a refresh.
        </p>
      )}

      {/* While the load is failed the list is hidden, not shown
          read-only: the values on screen would be the optimistic ones
          the server just rejected, which is a lie next to an error. */}
      {!loadFailed &&
        sources !== null &&
        sections.map((sec) => {
          const visible = matchedBySection.get(sec.key) ?? sec.members
          // A section with nothing matching says nothing at all: 11
          // empty headings are noise, not results.
          if (q !== '' && visible.length === 0) return null
          // Search auto-opens a section only when its matches fit on
          // a screen; typing "e" matches 700+ boards, too many switch
          // rows to mount at once. A broader match keeps the heading
          // (with its count) and opens on tap.
          const expanded =
            (q !== '' && visible.length <= 50) || open.has(sec.key)
          return (
            <BundleSection
              key={sec.key}
              sec={sec}
              visible={visible}
              expanded={expanded}
              onToggleOpen={() => toggleOpen(sec.key)}
              enabledCount={enabledCount}
              bundleBusy={bundleBusy}
              setEnabled={setEnabled}
              applyGroup={applyGroup}
              bundleOff={bundleOff}
            />
          )
        })}

      {sources !== null && nothingMatches && (
        <EmptyText>
          No source matches “{search.trim()}”. If we should be watching that
          board, request it below.
        </EmptyText>
      )}
    </Panel>
  )
}
