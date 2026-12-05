'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { fmtInt } from '@/app/admin/lib/format'
import {
  applySourceGroup,
  listSourceGroups,
  listSources,
  patchSources,
  putSources,
} from '@/lib/jobs/tracker/client'
import { TrackerApiError } from '@/lib/jobs/tracker/types'
import type { JobSource, SourceGroup } from '@/lib/jobs/tracker/types'

/** The person's subscriptions, the bundles, and the one serialised writer
 *  every change goes through. */
export function useSubscriptions() {
  const [sources, setSources] = useState<JobSource[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [groups, setGroups] = useState<SourceGroup[]>([])
  /** Disables the bundle verbs while an apply-group runs. Single toggles
   *  stay live: they and the applies all pass through one write gate
   *  below, so nothing races and late clicks are re-applied on top of an
   *  apply's result rather than lost. */
  const [bundleBusy, setBundleBusy] = useState(false)

  // A failed bundle read must not be pixel-identical to a deployment
  // with no bundles: without the flag, the page silently retitled itself
  // "All sources" and the bundle verbs simply did not exist.
  const [groupsFailed, setGroupsFailed] = useState(false)
  const loadGroups = useCallback(() => {
    listSourceGroups()
      .then((g) => {
        setGroups(g)
        setGroupsFailed(false)
      })
      .catch(() => setGroupsFailed(true))
  }, [])

  /**
   * The write path. Writes must not overlap: two writes racing on one
   * subscription resolve in whichever order the network felt like, and
   * the loser's click silently unhappens. So one desired set is the
   * truth, `synced` mirrors what the server last confirmed, at most one
   * write is in flight, and EVERY write - single toggles and the bundle
   * verbs alike - goes through this gate. Where the API serves the delta
   * PATCH the flush sends {add, remove} and takes the response's
   * `enabled` as the new truth; older APIs get the whole set replayed
   * from a snapshot taken at send time (the live set keeps mutating
   * while a write is in flight, and resolving against its later contents
   * was the bug where mid-flight clicks were marked synced and never
   * written). A failed write freezes the refs and reloads: the rejected
   * delta must not be re-sent by the next click, and the reload must
   * re-seed all three refs before anything writes again.
   */
  const desired = useRef<Set<string> | null>(null)
  const synced = useRef<Set<string> | null>(null)
  /** Every name the list shows, and the subset the catalog has switched
   *  off; both read by presence from the rows. */
  const listed = useRef<Set<string>>(new Set())
  const offNames = useRef<Set<string>>(new Set())
  /** 'unknown' until a PATCH has been answered: the capability is proven
   *  by attempting it, not inferred from whether any row happens to
   *  carry metadata (a catalog of rows without kind/groups still serves
   *  PATCH). Row metadata upgrades this to 'yes' early; a 404/405 on the
   *  attempt downgrades it to 'no' and the full-replace PUT. */
  const canPatch = useRef<'unknown' | 'yes' | 'no'>('unknown')
  const inFlight = useRef(false)
  /** Work waiting for the desired set to be FULLY synced (bundle toasts,
   *  a deferred apply-group). Each entry carries BOTH outcomes: a failed
   *  write must not fire their success claims over a revert, but it must
   *  still run their cancellations - a queued apply-group's cancel is
   *  what re-enables the bundle verbs, and dropping it silently greyed
   *  every bundle button until a hard reload. */
  const settlers = useRef<Array<{ run: () => void; cancel: () => void }>>([])

  const load = useCallback(() => {
    listSources()
      .then((s) => {
        // A later good read clears the failure: without this the flag was
        // permanent, and the error banner sat over a live list forever.
        setLoadFailed(false)
        setSources(s)
        listed.current = new Set(s.map((x) => x.name))
        offNames.current = new Set(
          s.filter((x) => x.active === false).map((x) => x.name),
        )
        const on = new Set(s.filter((x) => x.enabled).map((x) => x.name))
        desired.current = new Set(on)
        synced.current = on
        // Row metadata proves the delta PATCH exists (same API change),
        // so it upgrades the capability early. Its ABSENCE proves
        // nothing - a catalog whose rows happen to carry no kind or
        // groups still serves PATCH - so absence leaves the capability
        // unknown, and the first write proves it by attempting.
        if (s.some((x) => x.kind !== undefined || x.groups !== undefined)) {
          canPatch.current = 'yes'
        }
      })
      .catch(() => setLoadFailed(true))
  }, [])

  useEffect(() => {
    load()
    loadGroups()
  }, [load, loadGroups])

  const flush = useCallback(() => {
    if (
      inFlight.current ||
      desired.current === null ||
      synced.current === null
    ) {
      return
    }
    const want = desired.current
    const have = synced.current
    // A held board the list does not show (the catalog switched it off,
    // and the API lists active boards only) is in `have` from the echo
    // but never in `want`, which was seeded from the rows. It is not a
    // thing this person turned off; leave it alone. Eight held boards
    // went that way on 2026-09-05 and every save named them.
    const unseen = [...have].filter((n) => !listed.current.has(n))
    for (const n of unseen) want.add(n)
    const add = [...want].filter((n) => !have.has(n))
    const remove = [...have].filter((n) => !want.has(n))
    if (add.length === 0 && remove.length === 0) {
      const done = settlers.current
      settlers.current = []
      for (const s of done) s.run()
      return
    }
    inFlight.current = true
    const sent = new Set(want)
    const viaPut = () => putSources([...sent]).then(() => sent)
    const write =
      canPatch.current === 'no'
        ? viaPut()
        : patchSources({
            ...(add.length > 0 ? { add } : {}),
            ...(remove.length > 0 ? { remove } : {}),
          })
            .then((r) => {
              canPatch.current = 'yes'
              return new Set(r.enabled)
            })
            .catch((e) => {
              // Only an unproven capability falls back, and only on the
              // statuses that mean "no such write": a validation refusal
              // from a live PATCH must surface, not be retried as a PUT.
              if (
                canPatch.current === 'unknown' &&
                e instanceof TrackerApiError &&
                (e.status === 404 || e.status === 405)
              ) {
                canPatch.current = 'no'
                return viaPut()
              }
              throw e
            })
    write
      .then((now) => {
        synced.current = now
        inFlight.current = false
        flush()
      })
      .catch((e) => {
        inFlight.current = false
        // Cancel, never drop: the queued work's cleanup (re-enabling the
        // bundle verbs) must run even though its claims must not.
        const dropped = settlers.current
        settlers.current = []
        for (const s of dropped) s.cancel()
        // UNKNOWN_SOURCE refuses the whole write and says which name;
        // that sentence beats a generic failure.
        toast.error(
          e instanceof TrackerApiError
            ? `Not saved: ${e.message}`
            : 'Could not save your sources. Showing what the server has.',
        )
        desired.current = null
        synced.current = null
        load()
        loadGroups()
      })
  }, [load, loadGroups])

  const setEnabled = useCallback(
    (names: string[], enabled: boolean) => {
      if (desired.current === null) {
        // Frozen after a failed write, until the reload re-seeds.
        toast(
          'Reloading your sources after a failed save; try again in a moment.',
        )
        return
      }
      for (const n of names) {
        if (enabled) {
          // A switched-off board cannot be joined (the API answers
          // SOURCE_INACTIVE), so a bundle verb that sweeps one up skips it.
          if (offNames.current.has(n)) continue
          desired.current.add(n)
        } else desired.current.delete(n)
      }
      const want = desired.current
      setSources(
        (prev) =>
          prev?.map((s) =>
            s.enabled === want.has(s.name)
              ? s
              : { ...s, enabled: want.has(s.name) },
          ) ?? prev,
      )
      flush()
    },
    [flush],
  )

  /**
   * Bundle verbs, through the same gate as every toggle. On and Only use
   * apply-group (the server computes the set in one write); Off is the
   * one composed write, expressed as a delta like any other. An apply
   * that finds a write in flight waits its turn via the settler queue,
   * and clicks made WHILE the apply runs are re-applied on top of the
   * server's new baseline rather than discarded - overwriting `desired`
   * wholesale was the race this path exists to prevent.
   */
  const applyGroup = useCallback(
    (name: string, mode: 'replace' | 'add') => {
      setBundleBusy(true)
      const run = () => {
        if (desired.current === null) {
          setBundleBusy(false)
          return
        }
        inFlight.current = true
        const base = new Set(desired.current)
        applySourceGroup(name, mode)
          .then(({ enabled }) => {
            const now = desired.current ?? base
            const next = new Set(enabled)
            for (const n of now) if (!base.has(n)) next.add(n)
            for (const n of base) if (!now.has(n)) next.delete(n)
            desired.current = next
            synced.current = new Set(enabled)
            setSources(
              (prev) =>
                prev?.map((src) => ({
                  ...src,
                  enabled: next.has(src.name),
                })) ?? prev,
            )
            loadGroups()
            toast.success(
              mode === 'replace'
                ? `Only the ${name} sources are on now.`
                : `The ${name} sources are on.`,
            )
          })
          .catch(() =>
            toast.error('Could not apply that bundle; nothing changed.'),
          )
          .finally(() => {
            setBundleBusy(false)
            inFlight.current = false
            flush()
          })
      }
      if (inFlight.current) {
        settlers.current.push({
          run,
          // The apply never happens, so its busy-lock must not survive
          // it, and the person is told rather than left with dead verbs.
          cancel: () => {
            setBundleBusy(false)
            toast.error(
              `The ${name} bundle was not applied: the save before it failed.`,
            )
          },
        })
      } else run()
    },
    [loadGroups, flush],
  )

  const bundleOff = useCallback(
    (b: SourceGroup) => {
      if (desired.current === null) return
      const memberSet = new Set(b.members)
      const turnedOff = [...desired.current].filter((n) =>
        memberSet.has(n),
      ).length
      // The toast waits for the write to actually land (the settler queue
      // drains only when desired and synced agree), so a later failure
      // cannot produce a success and an error for one action.
      settlers.current.push({
        run: () => {
          toast.success(
            `Turned off ${fmtInt(turnedOff)} ${b.name} source${turnedOff === 1 ? '' : 's'}.`,
          )
          loadGroups()
        },
        // The write failed and the flush's own toast says so; this claim
        // simply never fires.
        cancel: () => {},
      })
      setEnabled(b.members, false)
    },
    [setEnabled, loadGroups],
  )

  return {
    sources,
    loadFailed,
    groups,
    groupsFailed,
    bundleBusy,
    load,
    setEnabled,
    applyGroup,
    bundleOff,
  }
}

export type Subscriptions = ReturnType<typeof useSubscriptions>
