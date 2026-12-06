'use client'

import { Fragment, useState } from 'react'
import { Save, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  Hint,
  Input,
  Ledger,
  LedgerHead,
  Menu,
  Panel,
  PanelHead,
  SubLine,
  Tag,
  Td,
  Th,
} from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import { CadenceConfirm, CategoryOffConfirm } from './category-confirms'
import { intervalOptions, op, uniformInterval } from './source-ops'
import type { SourceLedger } from './use-source-ledger'

/** The one-click source packs: a ledger of bundles, the member picker and
 *  the create/replace form. */
export function BundlesPanel({ ledger }: { ledger: SourceLedger }) {
  const {
    sources,
    bundles,
    busy,
    setBusy,
    pendingCadence,
    setPendingCadence,
    pendingOff,
    setPendingOff,
    grpName,
    setGrpName,
    grpMembers,
    setGrpMembers,
    grpDescription,
    setGrpDescription,
    grpPicker,
    setGrpPicker,
    grpAdd,
    setGrpAdd,
    load,
    switchCategory,
    applyCadence,
    deleteBundle,
    hasKinds,
    hasIntervals,
    byName,
    bundleState,
  } = ledger
  // Folded by default: it sits above the source list (which grows as it
  // is scrolled, so nothing can follow it), and a long list of bundle
  // definitions open there would push the sources out of view.
  const [open, setOpen] = useState(false)
  return (
    <Panel className="mb-4">
      <PanelHead
        title="Bundles"
        description="The one-click source packs users can apply on their Sources page. Saving a name that exists replaces that bundle."
        actions={
          <Btn
            variant="outline"
            size="sm"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open
              ? 'Hide bundles'
              : `Edit ${fmtInt(bundles.length)} ${bundles.length === 1 ? 'bundle' : 'bundles'}`}
          </Btn>
        }
      />
      {open && (
        <>
          {/* A ledger: one bundle per row, the name and description in the
              first cell with the membership one tap away, the count and
              the cadence as columns, the verbs in the last cell. The old
              row was one wrapping line of verbs-then-name-then-CSV-then-
              menu-then-description (Kanishk: "very unreadable"). */}
          {bundles.length > 0 && (
            <div className="-mx-4 mt-3 border-y border-[var(--x-hair)]">
              <Ledger minW={720}>
                <LedgerHead>
                  <Th>Bundle</Th>
                  {hasKinds && <Th right>Active</Th>}
                  {hasIntervals && <Th>Pull every</Th>}
                  <td className="w-72" />
                </LedgerHead>
                <tbody>
                  {bundles.map((b) => {
                    const st = bundleState(b)
                    const span = 2 + (hasKinds ? 1 : 0) + (hasIntervals ? 1 : 0)
                    const confirming =
                      pendingCadence?.key === `group:${b.name}` ||
                      pendingOff?.key === `group:${b.name}`
                    return (
                      <Fragment key={b.name}>
                        <tr className="border-b border-[var(--x-hair)] align-top last:border-0">
                          <Td className="py-2">
                            <span className="block font-mono text-xs text-[var(--x-ink)]">
                              {b.name}
                            </span>
                            {b.description && (
                              <span className="block text-xs text-[var(--x-slate)]">
                                {b.description}
                              </span>
                            )}
                            {/* The membership needs a tap path: a 235-name
                                list behind a title attribute does not exist
                                on a phone. The Hint opens the full list as a
                                wrapping block under the count. */}
                            <SubLine>
                              {b.members.length === 0 ? (
                                'no members'
                              ) : (
                                <Hint text={b.members.join(', ')}>
                                  {fmtInt(b.members.length)} member
                                  {b.members.length === 1 ? '' : 's'}
                                </Hint>
                              )}
                            </SubLine>
                          </Td>
                          {hasKinds && (
                            <Td num className="py-2">
                              {b.members.length > 0 ? (
                                <>
                                  {fmtInt(st.active)}
                                  <span className="text-[var(--x-ash)]">
                                    {' / '}
                                    {fmtInt(b.members.length)}
                                  </span>
                                </>
                              ) : (
                                ''
                              )}
                            </Td>
                          )}
                          {hasIntervals && (
                            <Td className="py-2">
                              {b.members.length > 0 && (
                                <Menu
                                  required
                                  label="Pull every"
                                  placeholder="varies"
                                  value={
                                    uniformInterval(st.intervals) !== null
                                      ? String(uniformInterval(st.intervals))
                                      : null
                                  }
                                  options={intervalOptions(
                                    uniformInterval(st.intervals),
                                  )}
                                  onChange={(v) =>
                                    v !== null &&
                                    setPendingCadence({
                                      key: `group:${b.name}`,
                                      selector: { group: b.name },
                                      hours: Number(v),
                                      label: b.name,
                                      count: bundleState(b).active,
                                    })
                                  }
                                />
                              )}
                            </Td>
                          )}
                          <Td className="py-2 text-right">
                            <span className="inline-flex flex-wrap justify-end gap-1.5">
                              {/* Explicit verbs like the format rows: a
                                  partial bundle has no honest switch
                                  position, so the count is the state and
                                  the verbs act. Same one-write endpoint
                                  (group selector), same confirm on the
                                  subtractive side. */}
                              {hasKinds && st.active < b.members.length && (
                                <ConfirmBtn
                                  variant="primary"
                                  size="sm"
                                  confirm={`Turn on ${fmtInt(b.members.length - st.active)} boards?`}
                                  disabled={busy || b.members.length === 0}
                                  onConfirm={() =>
                                    switchCategory(
                                      { group: b.name },
                                      { active: true },
                                    )
                                  }
                                >
                                  All on
                                </ConfirmBtn>
                              )}
                              {hasKinds && st.active > 0 && (
                                <Btn
                                  size="sm"
                                  disabled={busy}
                                  onClick={() =>
                                    setPendingOff({
                                      key: `group:${b.name}`,
                                      selector: { group: b.name },
                                      subscriptions: st.subscriptions,
                                      label: b.name,
                                    })
                                  }
                                >
                                  All off
                                </Btn>
                              )}
                              <Btn
                                size="sm"
                                onClick={() => {
                                  setGrpName(b.name)
                                  setGrpDescription(b.description ?? '')
                                  // A picker, not a 235-name CSV in a
                                  // one-line input: adding one company to
                                  // startups was text surgery.
                                  setGrpPicker([...b.members])
                                  setGrpAdd('')
                                }}
                              >
                                Edit
                              </Btn>
                              <ConfirmBtn
                                variant="outline"
                                size="sm"
                                className="text-[var(--x-danger)]"
                                confirm="Really delete?"
                                title="Delete this bundle (member sources are untouched)"
                                onConfirm={() => deleteBundle(b.name)}
                              >
                                <Trash2
                                  className="h-3.5 w-3.5"
                                  strokeWidth={1.5}
                                />
                              </ConfirmBtn>
                            </span>
                          </Td>
                        </tr>
                        {confirming && (
                          <tr className="border-b border-[var(--x-hair)] last:border-0">
                            <td colSpan={span} className="px-4 pb-3">
                              {pendingCadence?.key === `group:${b.name}` && (
                                <CadenceConfirm
                                  pending={pendingCadence}
                                  busy={busy}
                                  onConfirm={() => applyCadence(pendingCadence)}
                                  onCancel={() => setPendingCadence(null)}
                                />
                              )}
                              {pendingOff?.key === `group:${b.name}` && (
                                <CategoryOffConfirm
                                  pending={pendingOff}
                                  busy={busy}
                                  onConfirm={() =>
                                    switchCategory(pendingOff.selector, {
                                      active: false,
                                    })
                                  }
                                  onCancel={() => setPendingOff(null)}
                                />
                              )}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  })}
                </tbody>
              </Ledger>
            </div>
          )}
          {grpPicker !== null && (
            <div className="mt-3 rounded border border-[var(--x-hair)] p-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm text-[var(--x-ink)]">
                  Members of{' '}
                  <span className="font-mono text-xs">{grpName}</span>{' '}
                  <span className="text-xs text-[var(--x-slate)] tabular-nums">
                    {fmtInt(grpPicker.length)}
                  </span>
                </span>
                <Btn
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setGrpPicker(null)
                    setGrpName('')
                    setGrpDescription('')
                    setGrpAdd('')
                  }}
                >
                  Cancel
                </Btn>
              </div>
              <Input
                aria-label="Filter members or find sources to add"
                className="mt-2 w-full text-xs"
                placeholder="type to filter members, or to find sources to add…"
                value={grpAdd}
                onChange={(e) => setGrpAdd(e.target.value)}
              />
              {/* Removal: a chip per member, click removes. Above ~40 the
                  chips only render filtered, because a 235-chip wall is
                  the problem this picker replaces. */}
              {(grpPicker.length <= 40 || grpAdd.trim() !== '') && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {grpPicker
                    .filter(
                      (m) =>
                        grpAdd.trim() === '' ||
                        m.toLowerCase().includes(grpAdd.trim().toLowerCase()) ||
                        (byName
                          .get(m)
                          ?.company?.toLowerCase()
                          .includes(grpAdd.trim().toLowerCase()) ??
                          false),
                    )
                    .map((m) => (
                      <Tag
                        key={m}
                        tone="neutral"
                        onClick={() =>
                          setGrpPicker(
                            (prev) => prev?.filter((x) => x !== m) ?? prev,
                          )
                        }
                      >
                        {m} ✕
                      </Tag>
                    ))}
                </div>
              )}
              {grpPicker.length > 40 && grpAdd.trim() === '' && (
                <p className="mt-2 text-xs text-[var(--x-ash)]">
                  Type above to filter the {fmtInt(grpPicker.length)} members
                  for removal.
                </p>
              )}
              {grpAdd.trim() !== '' && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {(sources ?? [])
                    .filter(
                      (s) =>
                        !grpPicker.includes(s.name) &&
                        (s.name
                          .toLowerCase()
                          .includes(grpAdd.trim().toLowerCase()) ||
                          (s.company
                            ?.toLowerCase()
                            .includes(grpAdd.trim().toLowerCase()) ??
                            false)),
                    )
                    .slice(0, 8)
                    .map((s) => (
                      <Btn
                        key={s.name}
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          setGrpPicker((prev) =>
                            prev ? [...prev, s.name] : prev,
                          )
                        }
                      >
                        + {s.company ? `${s.company} (${s.name})` : s.name}
                      </Btn>
                    ))}
                </div>
              )}
            </div>
          )}

          <div className="mt-2 grid gap-2 lg:grid-cols-[11rem_1fr]">
            <Input
              aria-label="Bundle name"
              className="font-mono"
              placeholder="bundle name"
              value={grpName}
              onChange={(e) => setGrpName(e.target.value)}
            />
            {grpPicker === null && (
              <Input
                aria-label="Bundle members, comma separated"
                className="min-w-0 font-mono text-xs"
                placeholder="members, comma separated"
                value={grpMembers}
                onChange={(e) => setGrpMembers(e.target.value)}
              />
            )}
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <Input
              aria-label="Bundle description"
              className="min-w-0 flex-1"
              placeholder="one-line description users see"
              value={grpDescription}
              onChange={(e) => setGrpDescription(e.target.value)}
            />
            <Btn
              variant="outline"
              disabled={
                busy ||
                !grpName.trim() ||
                (grpPicker === null ? !grpMembers.trim() : false)
              }
              onClick={() => {
                setBusy(true)
                op({
                  op: 'group_upsert',
                  name: grpName.trim(),
                  members:
                    grpPicker !== null
                      ? grpPicker
                      : grpMembers
                          .split(',')
                          .map((m) => m.trim())
                          .filter(Boolean),
                  description: grpDescription.trim() || undefined,
                })
                  .then(() => {
                    toast.success('Bundle saved.')
                    setGrpName('')
                    setGrpMembers('')
                    setGrpDescription('')
                    setGrpPicker(null)
                    setGrpAdd('')
                    load()
                  })
                  .catch(() => toast.error('could not save the bundle'))
                  .finally(() => setBusy(false))
              }}
            >
              <Save className="h-3.5 w-3.5" strokeWidth={1.5} /> Save bundle
            </Btn>
          </div>
        </>
      )}
    </Panel>
  )
}
