'use client'

import { useCallback, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import {
  Btn,
  ConnectionFooter,
  ConnectionRows,
  fetchListJson,
  Hint,
  Input,
  Ledger,
  LedgerHead,
  PageHeader,
  Panel,
  RefreshButton,
  SwitchRow,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  useConnection,
} from '../ui/kit'
import { ViewBar } from '../ui/views'
import { useDebouncedValue } from '../lib/use-debounced-value'
import { errorMessage, fmtDateTime, fmtInt } from '../lib/format'
import type { AdminLocation, AdminLocations } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

type Place = { country: string; region: string; city: string }

/**
 * The location strings postings carry, and what the classifier made of
 * each. Location criteria match PLACES ("UK" takes London), so a string the
 * model could not place escapes every location criterion. That makes the
 * unplaced strings a worklist, and it is the page's default: ordered by the
 * open postings each one holds back, so placing the first row reaches the
 * most postings. Every string is the second view.
 *
 * Corrections are the API's to validate (ISO-2 country, US state / CA
 * province region): a refusal comes back as its own sentence.
 */
export default function LocationsPage() {
  const params = useSearchParams()
  const router = useRouter()
  const pathname = usePathname()
  const everything = params.get('view') === 'all'
  const [search, setSearch] = useState(() => params.get('q') ?? '')
  const debouncedSearch = useDebouncedValue(search, 300)
  const [editing, setEditing] = useState<string | null>(null)

  const setView = (all: boolean) => {
    const p = new URLSearchParams(params.toString())
    if (all) p.set('view', 'all')
    else p.delete('view')
    setEditing(null)
    router.replace(`${pathname}${p.size ? `?${p}` : ''}`, { scroll: false })
  }

  const list = useConnection<AdminLocation, AdminLocations>({
    query: JSON.stringify([everything, debouncedSearch]),
    nodeKey: (r) => r.text,
    fetchPage: (after, first, signal) => {
      const qs = new URLSearchParams({ first: String(first) })
      if (after) qs.set('after', after)
      if (!everything) qs.set('unplaced', 'true')
      if (debouncedSearch) qs.set('q', debouncedSearch)
      return fetchListJson(`${BASE_PATH}/admin/api/locations?${qs}`, signal)
    },
  })
  const page = list.page

  const saved = useCallback(
    (row: AdminLocation, placed: boolean) => {
      setEditing(null)
      // A string placed by hand leaves the worklist; in the full list it
      // is patched where it stands, so neither loses the scroll position.
      list.update((nodes) =>
        !everything && placed
          ? nodes.filter((n) => n.text !== row.text)
          : nodes.map((n) => (n.text === row.text ? row : n)),
      )
    },
    [everything, list],
  )

  return (
    <div>
      <PageHeader
        title="Locations"
        count={
          page
            ? everything
              ? fmtInt(page.total_all)
              : fmtInt(page.unplaced_count)
            : undefined
        }
        description={
          page ? (
            <>
              {fmtInt(page.unplaced_count)} strings match no location criterion,
              and {fmtInt(page.unplaced_open_postings)} open postings carry one.{' '}
              <Hint text="An unplaced string is one the model could not put in a place: a work arrangement (Hybrid), a list, a region, a bare town name. Placing it by hand lets every location criterion match it on the next run.">
                What makes one unplaced
              </Hint>
            </>
          ) : (
            'What the classifier made of every location string postings carry.'
          )
        }
        actions={
          <RefreshButton onClick={list.refresh} loading={list.refreshing} />
        }
      />

      <Panel flush>
        <div className="px-4 pt-3">
          <TabRow
            tabs={[
              {
                label: page
                  ? `Unplaced ${fmtInt(page.unplaced_count)}`
                  : 'Unplaced',
                active: !everything,
                onClick: () => setView(false),
              },
              {
                label: 'Every string',
                active: everything,
                onClick: () => setView(true),
              },
            ]}
          />
        </div>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="Search location text…"
        />
        <ViewBar
          surface="locations"
          pristine={!params.has('q') && !params.has('view')}
          current={{ view: everything ? 'all' : '', q: search }}
          onApply={(p) => {
            setView(p.view === 'all')
            setSearch(p.q ?? '')
          }}
        />
        <Ledger minW={860} busy={list.switching}>
          <LedgerHead>
            <Th>Text</Th>
            <Th right>Open postings</Th>
            <Th>Place</Th>
            <Th>Classified</Th>
          </LedgerHead>
          <tbody>
            {list.nodes.map((r) => (
              <Tr
                key={r.text}
                label={`Edit ${r.text}`}
                onOpen={() => setEditing(editing === r.text ? null : r.text)}
                className="align-top"
              >
                <Td mono className="py-2.5">
                  {r.text}
                </Td>
                <Td num className="py-2.5">
                  {r.open_postings ? fmtInt(r.open_postings) : ''}
                </Td>
                {editing === r.text ? (
                  <Td
                    colSpan={2}
                    onClick={(e) => e.stopPropagation()}
                    className="py-2"
                  >
                    <PlaceEditor
                      row={r}
                      onCancel={() => setEditing(null)}
                      onSaved={saved}
                      onUnknown={list.refresh}
                    />
                  </Td>
                ) : (
                  <>
                    <Td className="py-2.5">
                      <PlaceCell row={r} />
                    </Td>
                    <Td muted nowrap className="py-2.5">
                      <Provenance row={r} />
                    </Td>
                  </>
                )}
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['wide', 'num', 'text', 'text']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun={everything ? 'location strings' : 'unplaced strings'}
          empty={
            debouncedSearch
              ? 'No location strings match this search.'
              : 'Nothing is unplaced: every location string the classifier has seen resolved to a place.'
          }
        />
      </Panel>
    </div>
  )
}

/** What the string resolved to, as one cell: every place it names in the
 * order written, or the model's own answer that it names none. */
function PlaceCell({ row }: { row: AdminLocation }) {
  const places =
    row.places && row.places.length > 0
      ? row.places
      : row.country
        ? [{ country: row.country, region: row.region, city: row.city }]
        : []
  if (places.length === 0 && !row.remote) {
    return (
      <span className="text-xs text-[var(--x-slate)]">
        could not place: names no single place
      </span>
    )
  }
  return (
    <span className="flex flex-wrap gap-1.5">
      {places.map((pl, i) => (
        <Tag key={i} tone="neutral">
          {[pl.city, pl.region, pl.country].filter(Boolean).join(', ')}
        </Tag>
      ))}
      {row.remote && <Tag tone="quiet">remote</Tag>}
    </span>
  )
}

/** Who classified the string: "admin" is the hand-correction marker; null
 * means a writer that named no model, shown as the unknown it is. */
function Provenance({ row }: { row: AdminLocation }) {
  if (row.model === 'admin') return <Tag tone="neutral">hand-corrected</Tag>
  if (row.model === null)
    return <span className="text-[var(--x-ash)]">unknown provenance</span>
  return (
    <>
      {row.model}
      <span className="text-[var(--x-ash)]">
        {' · '}
        {fmtDateTime(row.classified_at)}
      </span>
    </>
  )
}

function toDraft(row: AdminLocation): Place[] {
  const places =
    row.places && row.places.length > 0
      ? row.places
      : [{ country: row.country, region: row.region, city: row.city }]
  return places.map((pl) => ({
    country: pl.country ?? '',
    region: pl.region ?? '',
    city: pl.city ?? '',
  }))
}

/** A string's places, edited as the list it is: "New York, London" is two
 * places, and the first doubles as the single-place fields the API keeps
 * for display. */
function PlaceEditor({
  row,
  onCancel,
  onSaved,
  onUnknown,
}: {
  row: AdminLocation
  onCancel: () => void
  onSaved: (row: AdminLocation, placed: boolean) => void
  /** The write's outcome is unknown: read the list again to find out. */
  onUnknown: () => void
}) {
  const [places, setPlaces] = useState<Place[]>(() => toDraft(row))
  const [remote, setRemote] = useState(row.remote)
  const [saving, setSaving] = useState(false)

  const setField = (i: number, field: keyof Place, value: string) =>
    setPlaces((prev) =>
      prev.map((pl, j) => (j === i ? { ...pl, [field]: value } : pl)),
    )

  const save = () => {
    const kept = places
      .filter((pl) => pl.country.trim() !== '')
      .map((pl) => ({
        country: pl.country.trim().toUpperCase(),
        region: pl.region.trim() ? pl.region.trim().toUpperCase() : null,
        city: pl.city.trim() || null,
      }))
    const first = kept[0] ?? { country: null, region: null, city: null }
    setSaving(true)
    fetch(`${BASE_PATH}/admin/api/locations`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        text: row.text,
        country: first.country,
        region: first.region,
        city: first.city,
        remote,
        places: kept.map((pl) => ({
          country: pl.country,
          ...(pl.region ? { region: pl.region } : {}),
          ...(pl.city ? { city: pl.city } : {}),
        })),
      }),
    })
      .then(async (r) => {
        if (!r.ok) {
          const d = (await r.json().catch(() => null)) as unknown
          // A refusal is the API's validation sentence; the row stays open
          // with what was typed so it can be fixed.
          toast.error(
            errorMessage(d) ?? `Not saved: the API answered ${r.status}.`,
          )
          return
        }
        toast.success('Placed. Filters pick it up on their next run.')
        onSaved(
          {
            ...row,
            ...first,
            places: kept,
            remote,
            model: 'admin',
          },
          kept.length > 0 || remote,
        )
      })
      .catch(() => {
        toast.error('Not saved: the request did not complete.')
        onUnknown()
      })
      .finally(() => setSaving(false))
  }

  return (
    <span className="flex flex-wrap items-start gap-2">
      <span className="flex flex-col gap-2">
        {places.map((pl, i) => (
          <span key={i} className="flex flex-wrap items-center gap-2">
            <Input
              aria-label={`Place ${i + 1} country (ISO-2)`}
              className="w-16 font-mono text-xs uppercase"
              placeholder="US"
              value={pl.country}
              onChange={(e) => setField(i, 'country', e.target.value)}
            />
            <Input
              aria-label={`Place ${i + 1} region (US state or CA province)`}
              className="w-16 font-mono text-xs uppercase"
              placeholder="NY"
              value={pl.region}
              onChange={(e) => setField(i, 'region', e.target.value)}
            />
            <Input
              aria-label={`Place ${i + 1} city`}
              className="w-36 text-xs"
              placeholder="City"
              value={pl.city}
              onChange={(e) => setField(i, 'city', e.target.value)}
            />
            {places.length > 1 && (
              <Btn
                size="sm"
                aria-label={`Remove place ${i + 1}`}
                onClick={() =>
                  setPlaces((prev) => prev.filter((_, j) => j !== i))
                }
              >
                Remove
              </Btn>
            )}
          </span>
        ))}
        {places.length < MAX_PLACES && (
          <Btn
            size="sm"
            className="self-start"
            onClick={() =>
              setPlaces((prev) => [
                ...prev,
                { country: '', region: '', city: '' },
              ])
            }
          >
            Add a place
          </Btn>
        )}
      </span>
      <SwitchRow checked={remote} onChange={setRemote} label="remote" />
      <Btn variant="primary" disabled={saving} onClick={save}>
        {saving ? 'Saving…' : 'Save'}
      </Btn>
      <Btn variant="ghost" onClick={onCancel}>
        Cancel
      </Btn>
    </span>
  )
}

/** The API's own bound on a string's places (LocationPut.places). */
const MAX_PLACES = 20
