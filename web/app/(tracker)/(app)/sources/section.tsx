import { ChevronRight } from 'lucide-react'
import { Btn, ConfirmBtn, SubLine, SwitchRow, Tag } from '@/app/admin/ui/kit'
import { cn } from '@/lib/utils'
import { fmtInt, humanize } from '@/app/admin/lib/format'
import type { JobSource, SourceGroup } from '@/lib/jobs/tracker/types'
import type { Subscriptions } from './use-subscriptions'

/** One collapsible band of the catalog: a bundle, or the leftovers. */
export interface Section {
  key: string
  title: string
  description: string | null
  /** Present only for real bundles; the leftovers section has no bulk
   *  verbs because no endpoint names that set. */
  bundle: SourceGroup | null
  members: JobSource[]
}

/**
 * One source row. The switch is the only control; everything else is the
 * information a person needs to know what they are switching.
 */
function SourceRow({
  source,
  onToggle,
}: {
  source: JobSource
  onToggle: () => void
}) {
  // A board the catalog switched off: still held (the switch can turn
  // it off), never joinable (the API refuses a new subscription to it).
  const off = source.active === false
  return (
    <li className={cn('py-2.5', off && 'opacity-60')}>
      <SwitchRow
        checked={source.enabled}
        onChange={onToggle}
        disabled={off && !source.enabled}
        label={
          <span className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-sm text-[var(--x-ink)]">
              {source.company || source.name}
            </span>
            {off && (
              <Tag
                tone="warn"
                title="The catalog switched this board off; it collects nothing until it is back on. You can leave it, and nobody can join it."
              >
                switched off
              </Tag>
            )}
            {source.company && (
              <span className="font-mono text-[11px] text-[var(--x-ash)]">
                {source.name}
              </span>
            )}
            {source.kind && <Tag tone="quiet">{humanize(source.kind)}</Tag>}
          </span>
        }
        description={source.description}
      />
    </li>
  )
}

/** One bundle (or the leftovers): its heading with the bundle verbs, and
 *  its rows when expanded. */
export function BundleSection({
  sec,
  visible,
  expanded,
  onToggleOpen,
  enabledCount,
  bundleBusy,
  setEnabled,
  applyGroup,
  bundleOff,
}: {
  sec: Section
  visible: JobSource[]
  expanded: boolean
  onToggleOpen: () => void
  enabledCount: number
} & Pick<
  Subscriptions,
  'bundleBusy' | 'setEnabled' | 'applyGroup' | 'bundleOff'
>) {
  const on = sec.members.filter((s) => s.enabled).length
  // A switched-off board nobody holds can never come on, so
  // it does not make "All on" worth offering by itself.
  const unjoinable = sec.members.filter(
    (s) => s.active === false && !s.enabled,
  ).length
  const { bundle } = sec
  return (
    <section className="border-b border-[var(--x-hair)] last:border-0">
      {/* Two lines, not one: the name and its count, then the
          whole description, with the verbs beside them. One
          flex line carrying chevron, name, count, a truncated
          description and three ghost verbs was unreadable at
          every width. */}
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3">
        <button
          type="button"
          className="flex min-w-0 flex-1 items-start gap-2 text-left"
          aria-expanded={expanded}
          onClick={onToggleOpen}
        >
          <ChevronRight
            className={`mt-1 h-3.5 w-3.5 shrink-0 text-[var(--x-ash)] transition-transform ${expanded ? 'rotate-90' : ''}`}
            strokeWidth={1.5}
          />
          <span className="min-w-0">
            <span className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-sm text-[var(--x-ink)]">{sec.title}</span>
              <span className="text-xs text-[var(--x-slate)] tabular-nums">
                {fmtInt(on)} of {fmtInt(sec.members.length)} on
              </span>
            </span>
            {sec.description && (
              <SubLine className="text-xs text-[var(--x-slate)]">
                {sec.description}
              </SubLine>
            )}
          </span>
        </button>
        {bundle && (
          <span className="flex shrink-0 flex-wrap items-center gap-1.5">
            {on + unjoinable < sec.members.length && (
              <Btn
                size="sm"
                variant="primary"
                disabled={bundleBusy}
                onClick={() => applyGroup(bundle.name, 'add')}
              >
                All on
              </Btn>
            )}
            {/* Off is destructive at bundle scale (hundreds of
                sources in one click), so both subtractive
                verbs confirm with the count they would turn
                off - the same two-step every destructive
                action in these apps uses. */}
            {on > 0 && (
              <ConfirmBtn
                variant="outline"
                size="sm"
                confirm={`Turn off ${fmtInt(on)}?`}
                disabled={bundleBusy}
                onConfirm={() => bundleOff(bundle)}
              >
                All off
              </ConfirmBtn>
            )}
            {enabledCount - on > 0 ? (
              <ConfirmBtn
                variant="outline"
                size="sm"
                confirm={`Turn off the other ${fmtInt(enabledCount - on)}?`}
                disabled={bundleBusy}
                onConfirm={() => applyGroup(bundle.name, 'replace')}
              >
                Only these
              </ConfirmBtn>
            ) : (
              <Btn
                size="sm"
                disabled={bundleBusy}
                onClick={() => applyGroup(bundle.name, 'replace')}
              >
                Only these
              </Btn>
            )}
          </span>
        )}
      </div>
      {expanded && (
        <ul className="divide-y divide-[var(--x-hair)] border-t border-[var(--x-hair)] px-4">
          {visible.map((s) => (
            <SourceRow
              key={s.name}
              source={s}
              onToggle={() => setEnabled([s.name], !s.enabled)}
            />
          ))}
        </ul>
      )}
    </section>
  )
}
