'use client'

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'
import type { ReactNode } from 'react'
import {
  BarChart3,
  ClipboardCheck,
  FileText,
  ListChecks,
  Mail,
  Route,
  Settings,
  SlidersHorizontal,
  Sparkles,
  Table2,
  UserRound,
} from 'lucide-react'
import { Btn, Notice, RailShell, type RailItem } from '@/app/admin/ui/kit'
import { bootstrap } from '@/lib/jobs/tracker/client'
import { TrackerApiError } from '@/lib/jobs/tracker/types'
import type { Grants } from '@/lib/jobs/tracker/types'

/**
 * The app's information architecture, one place. Every screen is a real
 * route (deep-linkable, browser back works); the rail renders from this and
 * nothing else, so navigation and URLs cannot drift apart. Labels only;
 * collapsed mode shows tooltips.
 */
const NAV: RailItem[] = [
  // GROUPS MUST BE CONTIGUOUS. RailShell draws its divider wherever the
  // group changes from one entry to the next and the page header reads
  // the active entry's group as its eyebrow, so a group that appears in
  // two runs renders as two sections with the same name. Ordered so each
  // group is one run, most used first (a rail is read top-down, and the
  // first and last positions are the ones that get remembered).
  //
  // One entry per SUBJECT. Pages that are views of one subject (the three
  // readings of your mail, the two steps between a source and your board,
  // the rarely visited settings) are the entry's `pages`: the rail shows
  // the entry once and the shell renders the siblings as a sub-nav.
  { href: '/', label: 'Board', icon: Table2, group: 'Tracker' },
  {
    href: '/inbox',
    label: 'Decisions',
    icon: ListChecks,
    group: 'Tracker',
  },
  {
    href: '/pipeline',
    label: 'Pipeline',
    icon: Route,
    group: 'Tracker',
  },
  {
    href: '/stats',
    label: 'Stats',
    icon: BarChart3,
    group: 'Tracker',
  },
  {
    href: '/apply',
    label: 'Applying',
    icon: ClipboardCheck,
    group: 'Tracker',
  },
  // For you sits here, first in Discovery, for admins only (see FOR_YOU).
  {
    href: '/sources',
    label: 'Sources & filters',
    icon: SlidersHorizontal,
    group: 'Discovery',
    pages: [
      { href: '/sources', label: 'Sources' },
      { href: '/filters', label: 'Filters' },
    ],
  },
  {
    href: '/threads',
    label: 'Mail',
    icon: Mail,
    group: 'Mail',
    pages: [
      { href: '/threads', label: 'Conversations' },
      { href: '/mail', label: 'All mail' },
      { href: '/mail/unmatched', label: 'Unmatched' },
    ],
  },
  {
    href: '/profile',
    label: 'Profile',
    icon: UserRound,
    group: 'Settings',
  },
  {
    href: '/applications',
    label: 'Applications',
    icon: FileText,
    group: 'Settings',
  },
  {
    href: '/preferences',
    label: 'Settings',
    icon: Settings,
    group: 'Settings',
    pages: [
      { href: '/preferences', label: 'Preferences' },
      { href: '/settings', label: 'AI & keys' },
    ],
  },
]

/**
 * The For you page reads the catalog past the person's board, which the
 * API opens to administrators alone (GET /user/recommendations answers 403
 * to anyone else). The rail offers it on the same server-decided admin
 * flag the layout already passes in; the page still renders the API's 403
 * as its own state if reached by URL.
 */
const FOR_YOU: RailItem = {
  href: '/for-you',
  label: 'For you',
  icon: Sparkles,
  group: 'Discovery',
}

/** The rail for this viewer: For you joins Discovery, first, for admins. */
function navFor(isAdmin: boolean): RailItem[] {
  if (!isAdmin) return NAV
  const at = NAV.findIndex((item) => item.group === 'Discovery')
  return [...NAV.slice(0, at), FOR_YOU, ...NAV.slice(at)]
}

interface TrackerContextValue {
  grants: Grants | null
  /** The API's numeric user id (drives the realtime user channel). */
  userId: number | null
  /** The viewer is an infra-admin (from the session's groups, decided
   *  server-side in the layout). The API relaxes a few limits for admins,
   *  the posting-age cap among them, and the pages say the right limit. */
  isAdmin: boolean
  refreshGrants: () => void
}

const TrackerContext = createContext<TrackerContextValue>({
  grants: null,
  userId: null,
  isAdmin: false,
  refreshGrants: () => {},
})

export function useTracker(): TrackerContextValue {
  return useContext(TrackerContext)
}

export function TrackerShell({
  children,
  isAdmin = false,
}: {
  children: ReactNode
  isAdmin?: boolean
}) {
  const [grants, setGrants] = useState<Grants | null>(null)
  const [userId, setUserId] = useState<number | null>(null)
  const [signupsClosed, setSignupsClosed] = useState(false)
  // A failed bootstrap is not nothing: grants stay null, so every surface
  // that reads them quietly degrades. Say it once, at the shell, with the
  // retry the sentence implies.
  const [bootFailed, setBootFailed] = useState(false)

  const refreshGrants = useCallback(() => {
    bootstrap()
      .then((r) => {
        setBootFailed(false)
        setGrants(r.grants)
        const id = (r.user as { id?: number }).id
        setUserId(typeof id === 'number' ? id : null)
      })
      .catch((e: unknown) => {
        if (e instanceof TrackerApiError && e.code === 'SIGNUPS_DISABLED') {
          setSignupsClosed(true)
        } else {
          setBootFailed(true)
        }
      })
  }, [])

  // First load upserts the user server-side and returns their grants.
  useEffect(refreshGrants, [refreshGrants])

  const overBudget =
    grants !== null &&
    grants.key_source === 'owner' &&
    (grants.weekly_token_budget ?? 0) > 0 &&
    grants.spent_this_week >= (grants.weekly_token_budget ?? 0)

  // Stable identity: a fresh object literal re-rendered every consumer
  // of useTracker() on any shell state change.
  const ctxValue = useMemo(
    () => ({ grants, userId, isAdmin, refreshGrants }),
    [grants, userId, isAdmin, refreshGrants],
  )

  const nav = useMemo(() => navFor(isAdmin), [isAdmin])

  if (signupsClosed) {
    return (
      <div className="rampx flex min-h-screen flex-col items-center justify-center gap-2 bg-[var(--x-canvas)] p-8 text-center">
        <h1 className="text-lg text-[var(--x-ink)]">
          Signups are currently closed
        </h1>
        <p className="max-w-sm text-sm text-[var(--x-slate)]">
          The job tracker is not taking new accounts right now. If you were
          invited, ask an administrator to open signups and then reload this
          page.
        </p>
      </div>
    )
  }

  return (
    <TrackerContext.Provider value={ctxValue}>
      <RailShell
        nav={nav}
        brand="Job Tracker"
        rootHref="/"
        // An administrator's way across to the admin; nobody else has one.
        exit={isAdmin ? { href: '/admin', label: 'Admin' } : undefined}
        storageKey="job-tracker:rail"
        defaultEyebrow="Tracker"
        banner={
          // Pinned over the page, not in its flow: both notices are known
          // only after bootstrap answers, and in the flow they pushed every
          // page down by their height once it did. Over budget is a steady
          // state for whoever is in it, so that was every load for them. The
          // card underlay makes the tinted wash opaque over what is below.
          (bootFailed || overBudget) && (
            <div className="fixed right-4 bottom-4 left-4 z-40 flex flex-col gap-2 sm:left-auto sm:w-[28rem]">
              {bootFailed && (
                <div className="rounded bg-[var(--x-card)]">
                  <Notice
                    tone="danger"
                    actions={
                      <Btn variant="outline" onClick={refreshGrants}>
                        Retry
                      </Btn>
                    }
                  >
                    Could not load your account, so budget and key details are
                    missing from this view.
                  </Notice>
                </div>
              )}
              {overBudget && (
                <div className="rounded bg-[var(--x-card)]">
                  <Notice tone="danger">
                    Your weekly AI allowance is used up, so new postings are not
                    being filtered right now. Add your own key under AI &amp;
                    keys, or wait for the weekly reset.
                  </Notice>
                </div>
              )}
            </div>
          )
        }
      >
        {children}
      </RailShell>
    </TrackerContext.Provider>
  )
}
