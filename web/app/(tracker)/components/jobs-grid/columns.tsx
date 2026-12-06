import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import { themeQuartz } from 'ag-grid-community'
import { Flag, Link2 } from 'lucide-react'
import { toast } from 'sonner'
import { ExtLink, labelType, quietLink } from '@/app/admin/ui/kit'
import { fmtCompYearly, fmtDate } from '@/app/admin/lib/format'
import { formatDate } from '@/lib/date'
import { postingState } from '@/lib/jobs/tracker/posting-state'
import type { JobPatch, JobRow, JobStatus } from '@/lib/jobs/tracker/types'
import { cn } from '@/lib/utils'
import { StatusSelect } from '../status-select'

/** Skeleton bar for rows a block is still loading; no blank flashes. */
const SKELETON = (
  <span className="inline-block h-3 w-3/4 max-w-24 animate-pulse rounded bg-[var(--x-wash)] align-middle" />
)

/**
 * What a row may claim about the posting still being live, decided in one
 * place by `postingState` so this badge and the drawer's cannot disagree.
 *
 * 'closed' earns the danger tone because the closed check observed the
 * posting itself. 'unlisted' is the weaker claim the feed can actually
 * support and carries no semantic colour, because it is uncertainty and
 * uncertainty has no polarity: before the check existed this badge was
 * crimson on all 478 flagged rows, 114 of which were provably open.
 */
function ListingBadge({ job }: { job: JobRow }) {
  const state = postingState(job)
  if (!state) return null
  const closed = state === 'closed'
  const meaning = closed
    ? 'A re-check of the posting itself found it closed.'
    : 'This board no longer lists this posting; the posting itself has not been re-checked.'
  return (
    // A button, because the closed/unlisted distinction is the dead-
    // posting glossary's whole point and a title alone does not exist on
    // a phone. A Hint's inline expansion cannot fit a fixed-height grid
    // row, so the tap answers with the sentence instead. Capture phase
    // so the tap beats AG Grid's native row-selection handler; it sits
    // BESIDE the company button (nesting it inside was invalid DOM, and
    // that button's capture-stopPropagation ate this one's tap).
    <button
      type="button"
      title={meaning}
      onClickCapture={(e) => {
        e.stopPropagation()
        e.preventDefault()
        toast(meaning)
      }}
      className={cn(
        'ml-1.5 cursor-help align-middle',
        labelType,
        closed && 'text-[var(--x-danger)]',
      )}
    >
      {closed ? 'closed' : 'unlisted'}
    </button>
  )
}

function SkeletonOrValue(p: ICellRendererParams<JobRow>) {
  if (!p.data) return SKELETON
  return p.valueFormatted ?? (p.value == null ? '' : String(p.value))
}

/**
 * The status tag IS the menu: a tag-styled native select, so one click
 * opens the options directly with no edit-mode round trip. 'Not Applied'
 * maps to null on the wire. Tone mapping lives in status-tones.ts.
 */
function StatusCell(
  props: ICellRendererParams<JobRow> & {
    onPatch?: (jobId: string, patch: JobPatch) => void
    statuses?: string[]
  },
) {
  if (!props.data) return SKELETON
  const value = (props.value ?? null) as JobStatus | null
  return (
    <StatusSelect
      value={value}
      statuses={props.statuses}
      onChange={(next) =>
        props.onPatch?.(String(props.data!.job_id), { status: next })
      }
    />
  )
}

function LinkCell(props: ICellRendererParams<JobRow>) {
  if (!props.data) return SKELETON
  const url = props.value as string | undefined
  if (!url) return null
  return (
    <ExtLink
      href={url}
      className="inline-flex items-center gap-1 text-[var(--x-ash)] transition-colors hover:text-[var(--x-ink)]"
    >
      <Link2 className="h-3.5 w-3.5" strokeWidth={1.5} /> posting
    </ExtLink>
  )
}

/**
 * The column registry is the column definitions themselves: each colDef
 * carries its plain-language `context.hint`, and the Columns popover and
 * the sort labels derive from them. A separate catalog drifted (the
 * Waiting column existed in one list and not the other for a week).
 */
export interface ColumnEntry {
  id: string
  label: string
  hint: string
}

export function catalogOf(defs: ColDef<JobRow>[]): ColumnEntry[] {
  return defs
    .filter((c) => c.colId !== 'row_actions')
    .map((c) => ({
      id: String(c.colId ?? c.field ?? ''),
      label: c.headerName ?? String(c.field ?? ''),
      hint: (c.context as { hint?: string } | undefined)?.hint ?? '',
    }))
}

/** Friendly label for a server sort key: the Columns catalog where the
 *  key is a rendered column, sensible names for the rest. */
export function sortKeyLabel(catalog: ColumnEntry[], key: string): string {
  const col = catalog.find((c) => c.id === key)
  if (col) return col.label
  return key.replaceAll('_', ' ')
}

// The ledger skin: hairline dividers, wash hover, accent selection tint.
// Params reference the .rampx tokens so the board follows the theme swap
// with zero grid-specific branching (AG Grid resolves them via color-mix).
export const LEDGER_THEME = themeQuartz.withParams({
  accentColor: 'var(--x-accent)',
  fontSize: 13,
  headerFontWeight: 400,
  backgroundColor: 'var(--x-card)',
  foregroundColor: 'var(--x-ink)',
  headerBackgroundColor: 'var(--x-card)',
  headerTextColor: 'var(--x-ash)',
  borderColor: 'var(--x-hair)',
  rowHoverColor: 'var(--x-wash)',
  selectedRowBackgroundColor: 'var(--x-accent-wash)',
  wrapperBorderRadius: 0,
  wrapperBorder: false,
})

/** The board's columns, in their default order. */
export function boardColumns({
  applyPatch,
  statusOptions,
  setDetailJobId,
  setReporting,
}: {
  applyPatch: (jobId: string, patch: JobPatch) => void
  statusOptions: string[]
  setDetailJobId: (id: string) => void
  setReporting: (job: JobRow) => void
}): ColDef<JobRow>[] {
  return [
    {
      field: 'company',
      headerName: 'Company',
      context: { hint: 'Company name, from the posting.' },
      sortable: true,
      pinned: 'left',
      width: 160,
      headerTooltip: 'Click a company to open the full job detail.',
      cellRenderer: (p: ICellRendererParams<JobRow>) =>
        p.data ? (
          // The badge sits BESIDE the company button, not inside it: a
          // button cannot nest in a button, and the outer capture-phase
          // stopPropagation was eating the badge's own tap.
          <span className="flex max-w-full items-center">
            <button
              type="button"
              title="Open the full job detail"
              className={cn(
                'min-w-0 truncate text-left',
                quietLink,
                !p.value && 'text-[var(--x-slate)]',
              )}
              // Capture phase: AG Grid's own native click handlers (row
              // selection) run before React's bubbled synthetic events,
              // so a plain stopPropagation is too late to stop the
              // select.
              onClickCapture={(e) => {
                e.stopPropagation()
                if (p.data) setDetailJobId(p.data.job_id)
              }}
            >
              {/* A posting with no company still opens: an empty
                  button was zero pixels wide and left the row with no
                  way into its detail. */}
              {p.value || 'Unknown company'}
            </button>
            <ListingBadge job={p.data} />
          </span>
        ) : (
          SKELETON
        ),
    },
    {
      field: 'size',
      headerName: 'Size',
      context: { hint: 'How big the company is.' },
      width: 120,
      editable: true,
    },
    {
      colId: 'location',
      headerName: 'Location',
      context: { hint: 'Where the role is based.' },
      width: 150,
      valueGetter: (p) => p.data?.locations.join('; ') ?? '',
    },
    {
      field: 'comp_text',
      colId: 'comp',
      headerName: 'Comp / yr',
      context: {
        hint: 'Yearly pay, when the posting lists it. Blank when it states a one-off amount or no pay period.',
      },
      sortable: true,
      width: 130,
      headerTooltip:
        'Yearly equivalent, normalised from whatever the posting advertised. ' +
        'Open the row to see the original wording. Blank when the posting ' +
        'states a one-off amount, or no pay period, so there is no yearly ' +
        'figure.',
      // Sorting keys on comp_max, so the column DISPLAYS that
      // normalised number, not comp_text, the raw advertised string:
      // a column must not sort by a value it never shows.
      valueGetter: (p) => p.data?.comp_max ?? p.data?.comp_min ?? null,
      cellRenderer: (p: ICellRendererParams<JobRow>) => {
        if (!p.data) return SKELETON
        const yearly = fmtCompYearly(
          p.data.comp_min,
          p.data.comp_max,
          // The board's rows are US boards in practice, and stripping the
          // symbol from 96% of them to serve the 4% that state a currency
          // would trade a mostly-true convenience for widespread noise.
          // Stated here rather than assumed inside the formatter, so it is
          // one visible line to revisit when coverage improves.
          p.data.comp_currency ?? 'USD',
        )
        if (!yearly) return ''
        // comp_min and comp_max are ALWAYS the yearly equivalent (the
        // extractor multiplies the advertised figure by its period);
        // comp_period and comp_text describe what was advertised. The
        // figure stands alone: a period appended to the yearly number
        // reads $93,600 as an hourly rate.
        if (!p.data.comp_text) {
          return <span className="tabular-nums">{yearly}</span>
        }
        const meaning = `Advertised as ${p.data.comp_text}.`
        return (
          // A title alone is hover-only; a Hint's inline expansion
          // cannot fit a fixed-height grid row either (see ListingBadge
          // above), so a tap answers with the same sentence via a toast.
          <button
            type="button"
            title={meaning}
            onClickCapture={(e) => {
              e.stopPropagation()
              e.preventDefault()
              toast(meaning)
            }}
            className="cursor-help tabular-nums"
          >
            {yearly}
          </button>
        )
      },
    },
    {
      field: 'source',
      headerName: 'Source',
      context: { hint: 'Which job board it came from.' },
      sortable: true,
      width: 120,
    },
    {
      // Hidden until chosen from the columns picker: a saved layout
      // must not gain a column under the person. Blank on APIs that do
      // not serve it.
      field: 'ats',
      headerName: 'ATS',
      context: {
        hint: 'The applicant tracking system behind the posting (ashby, greenhouse, lever, ...), or the bare host when it is none of the known ones.',
      },
      sortable: false,
      width: 130,
      hide: true,
    },
    {
      field: 'url',
      headerName: 'App Link',
      context: { hint: 'Link to the application page.' },
      width: 110,
      cellRenderer: LinkCell,
      sortable: false,
      filter: false,
    },
    {
      field: 'title',
      headerName: 'Role',
      context: { hint: 'The job title.' },
      sortable: true,
      width: 210,
    },
    {
      colId: 'terms',
      headerName: 'Requirements/Terms',
      context: { hint: 'Full-time, internship, hybrid, and similar.' },
      width: 170,
      valueGetter: (p) => p.data?.terms.join(', ') ?? '',
    },
    {
      field: 'recruiter',
      headerName: 'Recruiter',
      context: { hint: 'Who is running the process, if you know.' },
      width: 140,
      editable: true,
      headerTooltip: 'Who is running the process, if you know.',
    },
    {
      field: 'connection1',
      headerName: 'Connection 1',
      context: { hint: 'Someone you know at the company.' },
      width: 150,
      editable: true,
      headerTooltip: 'Someone you know at the company.',
    },
    {
      field: 'connection2',
      headerName: 'Connection 2',
      context: { hint: 'A second person you know there.' },
      width: 150,
      editable: true,
    },
    {
      field: 'documents',
      headerName: 'Documents',
      context: { hint: 'Which resume or cover letter you used.' },
      width: 140,
      editable: true,
      headerTooltip: 'Which resume or cover letter you used.',
    },
    {
      field: 'added_at',
      headerName: 'Date Added',
      context: { hint: 'When this job first appeared in the tracker.' },
      sortable: true,
      width: 130,
      // Newest first by default so fresh postings land on top.
      sort: 'desc',
      valueFormatter: (p) => (p.value ? formatDate(p.value) : ''),
      headerTooltip: 'When this job first appeared in the tracker.',
    },
    {
      // The board's own date, distinct from Date Added (when we first
      // saw it). Served on every row and sortable since the start; the
      // grid never defined the column (the maintainer: "I still don't see a
      // column on my jobs for date posted"). Blank when the board gave
      // no date, never a dash that reads as a measurement.
      field: 'date_posted',
      headerName: 'Date Posted',
      context: {
        hint: 'The date the job board itself gave the posting. Blank when it gave none.',
      },
      sortable: true,
      width: 130,
      valueFormatter: (p) => (p.value ? fmtDate(String(p.value)) : ''),
    },
    {
      field: 'date_applied',
      headerName: 'Date Applied',
      context: { hint: 'When you applied.' },
      sortable: true,
      width: 140,
      editable: true,
      cellEditor: 'agDateStringCellEditor',
      // Date-only strings parse as UTC midnight; format them as local.
      valueFormatter: (p) => (p.value ? fmtDate(String(p.value)) : ''),
    },
    {
      colId: 'waiting',
      headerName: 'Waiting',
      context: { hint: 'Days since you applied with no answer recorded.' },
      sortable: true,
      width: 110,
      headerTooltip: 'Days since you applied with no answer recorded.',
      valueGetter: (p) =>
        p.data?.date_applied
          ? Math.max(
              0,
              Math.floor(
                (Date.now() -
                  new Date(
                    `${String(p.data.date_applied).slice(0, 10)}T00:00:00`,
                  ).getTime()) /
                  86_400_000,
              ),
            )
          : null,
      valueFormatter: (p) => (p.value == null ? '' : `${p.value} days`),
      cellClass: 'tabular-nums',
    },
    {
      field: 'status',
      headerName: 'Status',
      context: { hint: 'Where the application stands.' },
      sortable: true,
      width: 220,
      // One click on the tag opens the options directly; no edit mode.
      editable: false,
      cellRenderer: StatusCell,
      cellRendererParams: { onPatch: applyPatch, statuses: statusOptions },
      valueFormatter: (p) => (p.value ? String(p.value) : 'Not Applied'),
      headerTooltip:
        'Where this application stands. One click opens the list; "Not Applied" clears it.',
    },
    {
      field: 'notes',
      headerName: 'Comments/Notes',
      context: { hint: 'Your own notes.' },
      flex: 1,
      minWidth: 200,
      editable: true,
      cellEditor: 'agLargeTextCellEditor',
      cellEditorPopup: true,
    },
    {
      // Named for a screen reader; admin.css hides the text, the
      // column is a single flag icon.
      headerName: 'Report',
      colId: 'row_actions',
      pinned: 'right',
      width: 44,
      sortable: false,
      filter: false,
      resizable: false,
      cellRenderer: (p: ICellRendererParams<JobRow>) =>
        p.data ? (
          <button
            type="button"
            aria-label="Report bad data for this row"
            title="Something wrong with this row? Tell the maintainer."
            className="row-flag text-[var(--x-ash)] hover:text-[var(--x-danger)]"
            // Capture, like the company cell: a bubble-phase handler
            // runs after AG Grid's native row selection.
            onClickCapture={(e) => {
              e.stopPropagation()
              if (p.data) setReporting(p.data)
            }}
          >
            <Flag className="h-3.5 w-3.5" strokeWidth={1.5} />
          </button>
        ) : null,
    },
  ]
}

export const DEFAULT_COL_DEF: ColDef<JobRow> = {
  // Sorting and filtering are server-side now: only columns the API can
  // sort opt in, and the toolbar is the one filtering surface (header
  // filter popups would silently do nothing under the infinite model).
  sortable: false,
  filter: false,
  resizable: true,
  suppressHeaderMenuButton: false,
  // Loading blocks render skeleton bars instead of blank rows.
  cellRenderer: SkeletonOrValue,
}
