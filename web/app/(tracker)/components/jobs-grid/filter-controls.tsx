'use client'

import {
  ActiveFilters,
  IncludeExcludeMenu,
  Menu,
  MultiMenu,
  SwitchRow,
} from '@/app/admin/ui/kit'
import { ColumnFilterEditor } from '@/app/admin/ui/column-filter-editor'
import {
  columnFilterLabel,
  listValues,
  placeLabel,
  withPicks,
  type ColumnFilter,
  type FacetValue,
  type FilterField,
} from '@/lib/jobs/tracker/column-filters'
import type { BoardFilters } from './datasource'

type SetFilters = (
  next: Partial<BoardFilters>,
  options?: { persist?: boolean },
) => void

/** Board picks the server counted, by field (the list's facets). */
export type Picks = { place?: FacetValue[]; company?: FacetValue[] }

/**
 * One field's any_of and none_of conditions as one checklist over the
 * counted picks. A chosen pick the counts no longer hold stays listed at
 * 0, so the control can still show and clear it.
 */
function PickMenu({
  field,
  counts,
  label,
  anyText,
  columnFilters,
  setFilters,
  labelOf = (v) => v,
}: {
  field: string
  counts: FacetValue[]
  label: string
  anyText: string
  columnFilters: ColumnFilter[]
  setFilters: SetFilters
  labelOf?: (value: string) => string
}) {
  const picked = (operator: string) =>
    listValues(
      columnFilters.find((r) => r.field === field && r.operator === operator),
    )
  const include = picked('any_of')
  const exclude = picked('none_of')
  const options = [
    ...counts,
    ...[...include, ...exclude]
      .filter((v) => !counts.some((c) => c.value === v))
      .map((value) => ({ value, count: 0 })),
  ]
  return (
    <IncludeExcludeMenu
      label={label}
      anyText={anyText}
      include={include}
      exclude={exclude}
      labelOf={labelOf}
      onChange={(inc, exc) =>
        setFilters({
          columnFilters: withPicks(
            withPicks(columnFilters, field, 'any_of', inc),
            field,
            'none_of',
            exc,
          ),
        })
      }
      options={options.map((o) => ({
        value: o.value,
        label: `${labelOf(o.value)} (${o.count})`,
      }))}
    />
  )
}

/** The toolbar's filter menus: every board filter but the search box. */
export function FilterControls({
  filters,
  setFilters,
  statusOptions,
  sourceNames,
  atsOptions,
  filterFields,
  picks,
}: {
  filters: BoardFilters
  setFilters: SetFilters
  statusOptions: string[]
  sourceNames: string[]
  atsOptions: Array<{ ats: string; count: number }> | null
  filterFields: FilterField[]
  picks: Picks
}) {
  const {
    statuses: statusFilters,
    source: sourceFilter,
    ats: atsFilter,
    showHidden,
    columnFilters,
  } = filters
  // By presence: an API that does not offer the field gets no control.
  const offers = (key: string, operator: string) =>
    filterFields.some((f) => f.key === key && f.operators.includes(operator))
  return (
    <>
      {offers('place', 'any_of') && picks.place && (
        <PickMenu
          field="place"
          counts={picks.place}
          label="Location"
          anyText="Any location"
          labelOf={placeLabel}
          columnFilters={columnFilters}
          setFilters={setFilters}
        />
      )}
      {offers('company', 'any_of') && picks.company && (
        <PickMenu
          field="company"
          counts={picks.company}
          label="Company"
          anyText="Any company"
          columnFilters={columnFilters}
          setFilters={setFilters}
        />
      )}
      <MultiMenu
        values={statusFilters}
        onChange={(next) => setFilters({ statuses: next })}
        placeholder="All statuses"
        label="Statuses"
        options={['', ...statusOptions].map((st) => ({
          value: st,
          label: st || 'Not Applied',
        }))}
      />
      <Menu
        value={sourceFilter || null}
        onChange={(v) => setFilters({ source: v ?? '' })}
        placeholder="All sources"
        label="Filter by source"
        options={sourceNames.map((s) => ({ value: s, label: s }))}
      />
      {atsOptions !== null && atsOptions.length > 0 && (
        <Menu
          value={atsFilter || null}
          onChange={(v) => setFilters({ ats: v ?? '' })}
          placeholder="All ATS"
          label="Filter by applicant tracking system"
          options={[
            ...atsOptions,
            // The chosen ATS stays listed when the lens counts leave
            // it out (nothing left under the other filters), so the
            // control can still show and clear it.
            ...(atsFilter !== '' && !atsOptions.some((a) => a.ats === atsFilter)
              ? [{ ats: atsFilter, count: 0 }]
              : []),
          ].map((a) => ({
            value: a.ats,
            label: `${a.ats} (${a.count})`,
          }))}
        />
      )}
      <SwitchRow
        className="items-center gap-1.5 text-xs whitespace-nowrap text-[var(--x-slate)]"
        checked={showHidden}
        onChange={(on) => setFilters({ showHidden: on })}
        label="Include hidden jobs"
      />
      {filterFields.length > 0 && (
        <ColumnFilterEditor
          scope="board"
          fields={filterFields}
          value={columnFilters}
          onApply={(rules) => setFilters({ columnFilters: rules })}
        />
      )}
    </>
  )
}

/** The applied filters as chips, each removable on its own. */
export function FilterChips({
  filters,
  setFilters,
  clearSearch,
  filterFields,
}: {
  filters: BoardFilters
  setFilters: SetFilters
  clearSearch: () => void
  filterFields: FilterField[]
}) {
  const {
    statuses: statusFilters,
    source: sourceFilter,
    ats: atsFilter,
    showHidden,
    columnFilters,
    search,
  } = filters
  return (
    <ActiveFilters
      filters={[
        ...columnFilters.map((rule, index) => ({
          key: `column:${index}`,
          label: columnFilterLabel(rule, filterFields),
          onRemove: () => {
            setFilters({
              columnFilters: columnFilters.filter((_, i) => i !== index),
            })
          },
        })),
        ...statusFilters.map((status) => ({
          key: `status:${status}`,
          label: `Status: ${status || 'Not Applied'}`,
          onRemove: () => {
            setFilters({
              statuses: statusFilters.filter((value) => value !== status),
            })
          },
        })),
        ...(sourceFilter
          ? [
              {
                key: 'source',
                label: `Source: ${sourceFilter}`,
                onRemove: () => setFilters({ source: '' }),
              },
            ]
          : []),
        ...(atsFilter
          ? [
              {
                key: 'ats',
                label: `ATS: ${atsFilter}`,
                onRemove: () => setFilters({ ats: '' }),
              },
            ]
          : []),
        ...(search
          ? [
              {
                key: 'search',
                label: `Search: ${search}`,
                onRemove: clearSearch,
              },
            ]
          : []),
        ...(showHidden
          ? [
              {
                key: 'hidden',
                label: 'Include hidden',
                onRemove: () => setFilters({ showHidden: false }),
              },
            ]
          : []),
      ]}
    />
  )
}
