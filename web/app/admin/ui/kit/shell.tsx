'use client'

/**
 * The app frame: the icon rail, the theme control, and the screen a
 * visitor without access gets.
 */

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  ArrowLeft,
  BarChart3,
  Briefcase,
  Building2,
  CircleDollarSign,
  Inbox,
  Layers,
  LayoutList,
  LayoutTemplate,
  Library,
  ListTodo,
  Mail,
  MapPin,
  Monitor,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Rss,
  SlidersHorizontal,
  Sun,
  Users,
  Workflow,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { Btn } from './controls'

const RAIL: RailItem[] = [
  // Each entry names its section. The rail draws a divider where the
  // section changes and the page header reads the active entry's section
  // as its eyebrow, so a new page is one entry here and nothing else
  // (a parallel route-to-section map drifted the moment a page moved).
  // Ordered so each section is contiguous. One entry per SUBJECT: pages
  // that are views of one subject are that entry's `pages`, which the
  // shell renders as the section sub-nav above the page.
  {
    href: '/admin/dashboard',
    label: 'Dashboard',
    icon: BarChart3,
    group: 'Monitor',
  },
  {
    href: '/admin/queue',
    label: 'Queue',
    icon: ListTodo,
    group: 'Monitor',
  },
  {
    href: '/admin/data-flow',
    label: 'Data flow',
    icon: Workflow,
    group: 'Monitor',
  },
  {
    href: '/admin',
    label: 'Responses',
    icon: LayoutList,
    group: 'Monitor',
  },
  {
    href: '/admin/mail',
    label: 'Mail',
    icon: Mail,
    group: 'Monitor',
    pages: [
      { href: '/admin/mail', label: 'Messages' },
      { href: '/admin/mail/analytics', label: 'Analytics' },
    ],
  },
  {
    href: '/admin/spend',
    label: 'AI spend',
    icon: CircleDollarSign,
    group: 'AI',
    pages: [
      { href: '/admin/spend', label: 'Spend' },
      { href: '/admin/models', label: 'Models' },
    ],
  },
  {
    href: '/admin/presets',
    label: 'Filters',
    icon: Library,
    group: 'AI',
  },
  {
    href: '/admin/job-profiles',
    label: 'Job profiles',
    icon: Layers,
    group: 'AI',
  },
  {
    href: '/admin/catalog',
    label: 'Postings',
    icon: Briefcase,
    group: 'Catalog',
    pages: [
      { href: '/admin/catalog', label: 'All postings' },
      { href: '/admin/jobs', label: 'Checked' },
    ],
  },
  {
    href: '/admin/sources',
    label: 'Sources',
    icon: Rss,
    group: 'Catalog',
  },
  {
    href: '/admin/companies',
    label: 'Companies',
    icon: Building2,
    group: 'Catalog',
  },
  {
    href: '/admin/locations',
    label: 'Locations',
    icon: MapPin,
    group: 'Catalog',
  },
  {
    href: '/admin/managed-boards',
    label: 'Managed boards',
    icon: LayoutTemplate,
    group: 'Catalog',
  },
  {
    href: '/admin/users',
    label: 'Users',
    icon: Users,
    group: 'People',
  },
  {
    href: '/admin/reports',
    label: 'Reports',
    icon: Inbox,
    group: 'People',
    pages: [
      { href: '/admin/reports', label: 'Reports' },
      { href: '/admin/list-feedback', label: 'List feedback' },
    ],
  },
  {
    href: '/admin/config',
    label: 'Config',
    icon: SlidersHorizontal,
    group: 'Settings',
  },
]

const EyebrowContext = createContext('Monitor')

export function useEyebrow(): string {
  return useContext(EyebrowContext)
}

export interface RailItem {
  href: string
  label: string
  icon: typeof ListTodo
  /** The rail section this entry belongs to: adjacent entries in
   *  different sections get a divider, and the active entry's section is
   *  the page header's eyebrow. */
  group?: string
  /** The pages that are views of this entry's one subject (the first is
   *  normally the entry's own href). The rail shows the entry once, lit
   *  on any of them, and the shell renders these as the section sub-nav
   *  above the page, so siblings never need cross-links of their own. */
  pages?: RailPage[]
}

export interface RailPage {
  href: string
  label: string
}

/** A route lies under `href`: the path itself or a descendant segment
 *  (so `/jobs` does not claim `/jobs-archive`). The app's root route is
 *  exact-match only, or it would claim every page. */
function routeMatches(pathname: string, href: string, rootHref: string) {
  if (href === rootHref) return pathname === href
  return pathname === href || pathname.startsWith(`${href}/`)
}

/**
 * The active rail entry and, inside it, the active sub-page. Longest
 * matching href wins across every entry and every page, so a nested route
 * lights ONE entry: with a plain first-match, /job-tracker/mail/unmatched
 * lit both "All mail" and "Unmatched" - two current-page markers is the
 * same as none.
 */
export function resolveActive(
  nav: RailItem[],
  pathname: string,
  rootHref: string,
): { item: RailItem | null; page: RailPage | null } {
  let best: { item: RailItem; page: RailPage | null; len: number } | null = null
  for (const item of nav) {
    const targets: Array<RailPage | null> = [null, ...(item.pages ?? [])]
    for (const page of targets) {
      const href = page?.href ?? item.href
      if (!routeMatches(pathname, href, rootHref)) continue
      if (best === null || href.length > best.len)
        best = { item, page, len: href.length }
    }
  }
  if (best === null) return { item: null, page: null }
  // A hit on the entry's own href still names its sub-page, when the
  // entry's pages list that href.
  const page =
    best.page ?? best.item.pages?.find((p) => p.href === best.item.href) ?? null
  return { item: best.item, page }
}

type ThemePref = 'light' | 'dark' | 'system'

const THEME_KEY = 'rampx-theme'

const THEME_CYCLE: ThemePref[] = ['system', 'light', 'dark']

/** Write the RESOLVED theme onto <html>; CSS keys off the attribute only. */
function applyTheme(pref: ThemePref) {
  const dark =
    pref === 'dark' ||
    (pref === 'system' &&
      window.matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.xTheme = dark ? 'dark' : 'light'
}

/**
 * Three states: explicit light, explicit dark, or system (the default,
 * stored as absence). The pre-paint script in each layout applies the same
 * resolution before hydration; this hook keeps it current afterwards,
 * including live OS theme changes while in system mode.
 */
function useThemePref(): [ThemePref, () => void] {
  const [pref, setPref] = useState<ThemePref>('system')
  useEffect(() => {
    const stored = localStorage.getItem(THEME_KEY)
    if (stored === 'light' || stored === 'dark') setPref(stored)
  }, [])
  useEffect(() => {
    applyTheme(pref)
    if (pref !== 'system') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => applyTheme('system')
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [pref])
  const cycle = () =>
    setPref((prev) => {
      const next =
        THEME_CYCLE[(THEME_CYCLE.indexOf(prev) + 1) % THEME_CYCLE.length]
      if (next === 'system') localStorage.removeItem(THEME_KEY)
      else localStorage.setItem(THEME_KEY, next)
      return next
    })
  return [pref, cycle]
}

const THEME_META: Record<
  ThemePref,
  { icon: typeof Sun; label: string; next: string }
> = {
  system: { icon: Monitor, label: 'System theme', next: 'light' },
  light: { icon: Sun, label: 'Light theme', next: 'dark' },
  dark: { icon: Moon, label: 'Dark theme', next: 'system' },
}

/**
 * The theme control, as a standalone button.
 *
 * It lived only inside `RailShell`, so the public board, which has no
 * rail, shipped with no way to change theme at all: it resolved the
 * stored preference and then offered nothing to change it with. Light
 * and dark are not an admin feature.
 *
 * Same three states and the same storage key as the rail's, so a reader
 * who has been inside the tracker and a reader who has only ever seen a
 * public board are choosing the same thing.
 */
export function ThemeToggle({ className }: { className?: string }) {
  const [pref, cycle] = useThemePref()
  const meta = THEME_META[pref]
  return (
    <button
      type="button"
      onClick={cycle}
      title={`${meta.label} (click for ${meta.next})`}
      aria-label={`${meta.label}, switch to ${meta.next}`}
      className={cn(
        'flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded border border-[var(--x-rule)] text-[var(--x-slate)] transition-colors hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)] [@media(hover:none)]:h-9 [@media(hover:none)]:w-9',
        className,
      )}
    >
      <meta.icon className="h-[17px] w-[17px]" strokeWidth={1.5} />
    </button>
  )
}

/**
 * The shared shell: a slim icon rail (line-art icons, soft-square active
 * state, label tooltips, expandable with a persisted preference) beside a
 * bone canvas. Both job apps render through this; only the nav differs.
 */
export function RailShell({
  nav,
  brand,
  brandNote,
  rootHref,
  storageKey,
  defaultEyebrow,
  banner,
  children,
}: {
  nav: RailItem[]
  brand: string
  /** Small muted note under the brand when expanded (e.g. demo-mode). */
  brandNote?: ReactNode
  /** The item treated as exact-match (the app's index route). */
  rootHref: string
  storageKey: string
  /** Eyebrow when no nav entry is active, or the active one has no group. */
  defaultEyebrow: string
  /** Full-width notice rendered above the page content. */
  banner?: ReactNode
  children: ReactNode
}) {
  const pathname = usePathname()
  // Width and offset come from html[data-x-rail] (set before paint); this
  // state only decides what renders inside the rail.
  const [expanded, setExpanded] = useState(false)
  useEffect(() => {
    const open = localStorage.getItem(storageKey) === '1'
    document.documentElement.dataset.xRail = open ? '1' : '0'
    setExpanded(open)
  }, [storageKey])
  const toggleRail = () => {
    setExpanded((e) => {
      localStorage.setItem(storageKey, e ? '0' : '1')
      document.documentElement.dataset.xRail = e ? '0' : '1'
      return !e
    })
  }
  const [themePref, cycleTheme] = useThemePref()
  const themeMeta = THEME_META[themePref]
  const active = resolveActive(nav, pathname, rootHref)
  const activeHref = active.item?.href ?? null
  const isActive = (href: string) => href === activeHref
  const eyebrow = active.item?.group ?? defaultEyebrow

  return (
    <div className="rampx min-h-screen bg-[var(--x-canvas)]">
      <DesktopRail
        nav={nav}
        brand={brand}
        brandNote={brandNote}
        expanded={expanded}
        toggleRail={toggleRail}
        isActive={isActive}
        themeMeta={themeMeta}
        cycleTheme={cycleTheme}
      />
      <PhoneStrip
        nav={nav}
        brand={brand}
        activeHref={activeHref}
        isActive={isActive}
        themeMeta={themeMeta}
        cycleTheme={cycleTheme}
      />

      <main className="x-main transition-[padding] duration-200">
        <EyebrowContext.Provider value={eyebrow}>
          {/* The one width rule for both apps: pages never cap themselves,
              the shell caps once, generously (a 1440p monitor is filled;
              an ultrawide gets margins rather than 3,000px table rows). */}
          <div className="mx-auto max-w-[1760px] px-5 py-5 lg:px-8">
            {banner}
            {active.item?.pages && (
              <SectionNav
                label={active.item.label}
                pages={active.item.pages}
                current={active.page}
              />
            )}
            {children}
          </div>
        </EyebrowContext.Provider>
      </main>
    </div>
  )
}

/**
 * The section sub-nav: the sibling pages of the active rail entry, as a
 * segmented control above the page header. It is links, not tabs (each
 * page is its own route, so back, refresh and a shared URL all land on
 * it), and it wears the segmented register rather than the underline of
 * `TabRow`, so a page that also has in-page tabs never shows two rows
 * that look alike but do different jobs.
 */
function SectionNav({
  label,
  pages,
  current,
}: {
  label: string
  pages: RailPage[]
  current: RailPage | null
}) {
  return (
    <nav
      aria-label={`${label} pages`}
      className="mb-3 flex max-w-full overflow-x-auto"
    >
      <div className="inline-flex shrink-0 gap-0.5 rounded-md border border-[var(--x-hair)] bg-[var(--x-rail)] p-0.5">
        {pages.map((page) => {
          const on = page.href === current?.href
          return (
            <Link
              key={page.href}
              href={page.href}
              aria-current={on ? 'page' : undefined}
              className={cn(
                'rounded border px-3 py-1 text-[13px] whitespace-nowrap transition-colors [@media(hover:none)]:py-2',
                on
                  ? 'border-[var(--x-hair)] bg-[var(--x-card)] text-[var(--x-ink)]'
                  : 'border-transparent text-[var(--x-slate)] hover:text-[var(--x-ink)]',
              )}
            >
              {page.label}
            </Link>
          )
        })}
      </div>
    </nav>
  )
}

type RailNavProps = {
  nav: RailItem[]
  brand: string
  isActive: (href: string) => boolean
  themeMeta: (typeof THEME_META)[ThemePref]
  cycleTheme: () => void
}

/** The desktop rail: brand, nav entries in sections, and the theme,
 *  collapse and way-out controls at its foot. */
function DesktopRail({
  nav,
  brand,
  brandNote,
  expanded,
  toggleRail,
  isActive,
  themeMeta,
  cycleTheme,
}: RailNavProps & {
  brandNote?: ReactNode
  expanded: boolean
  toggleRail: () => void
}) {
  // The three controls at the foot of the rail: theme, collapse, way out.
  const railControl = cn(
    'flex items-center gap-2.5 rounded text-[var(--x-ash)] transition-colors hover:bg-[var(--x-rail-active)]/50 hover:text-[var(--x-ink)]',
    expanded ? 'px-2.5 py-[7px] text-[13px]' : 'h-9 w-9 justify-center',
  )
  return (
    <nav
      aria-label={brand}
      className={cn(
        'x-rail fixed inset-y-0 left-0 z-30 hidden flex-col gap-0.5 border-r border-[var(--x-hair)] bg-[var(--x-rail)] py-3 transition-[width] duration-200 md:flex',
        expanded ? 'px-2' : 'items-center px-0',
      )}
    >
      <div
        className={cn(
          'mb-2 flex items-center gap-2 text-[var(--x-ink)]',
          expanded ? 'px-2.5 py-1' : 'justify-center py-1',
        )}
      >
        <Layers className="h-[18px] w-[18px] shrink-0" strokeWidth={1.5} />
        {expanded && (
          <span className="min-w-0 leading-tight">
            <span className="block text-[13px] tracking-tight whitespace-nowrap">
              {brand}
            </span>
            {brandNote}
          </span>
        )}
      </div>
      {nav.map(({ href, label, icon: Icon, group }, i) => {
        const active = isActive(href)
        // A hairline between sections, so a twelve-item rail reads as
        // sections rather than a column.
        const prev = nav[i - 1]?.group
        const newGroup =
          i > 0 && group !== undefined && prev !== undefined && group !== prev
        return (
          <Link
            key={href}
            href={href}
            title={expanded ? undefined : label}
            aria-current={active ? 'page' : undefined}
            className={cn(
              'flex items-center gap-2.5 rounded transition-colors duration-200',
              expanded
                ? 'px-2.5 py-[7px] text-[13px]'
                : 'h-9 w-9 justify-center',
              newGroup &&
                'mt-2 rounded-t-none border-t border-[var(--x-hair)] pt-2',
              active
                ? 'bg-[var(--x-rail-active)] text-[var(--x-ink)]'
                : 'text-[var(--x-slate)] hover:bg-[var(--x-rail-active)]/50 hover:text-[var(--x-ink)]',
            )}
          >
            <Icon className="h-[17px] w-[17px] shrink-0" strokeWidth={1.5} />
            {expanded && <span className="truncate">{label}</span>}
          </Link>
        )
      })}
      <div
        className={cn(
          'mt-auto flex flex-col gap-0.5',
          !expanded && 'items-center',
        )}
      >
        <button
          type="button"
          onClick={cycleTheme}
          title={`${themeMeta.label} (click for ${themeMeta.next})`}
          className={railControl}
        >
          <themeMeta.icon
            className="h-[17px] w-[17px] shrink-0"
            strokeWidth={1.5}
          />
          {expanded && <span>{themeMeta.label}</span>}
        </button>
        <button
          type="button"
          onClick={toggleRail}
          title={expanded ? 'Collapse' : 'Expand'}
          className={railControl}
        >
          {expanded ? (
            <>
              <PanelLeftClose
                className="h-[17px] w-[17px] shrink-0"
                strokeWidth={1.5}
              />
              <span>Collapse</span>
            </>
          ) : (
            <PanelLeftOpen className="h-[17px] w-[17px]" strokeWidth={1.5} />
          )}
        </button>
        <Link href="/" title="Back to Apps" className={railControl}>
          <ArrowLeft className="h-[17px] w-[17px] shrink-0" strokeWidth={1.5} />
          {expanded && <span>Apps</span>}
        </Link>
      </div>
    </nav>
  )
}

/**
 * The phone's horizontal icon strip.
 *
 * ANYTHING THAT LIVES ONLY IN THE RAIL DOES NOT EXIST ON MOBILE. The
 * `DesktopRail` is `hidden md:flex`, and this strip was built as a
 * replacement for the PAGE LIST rather than for the rail, so twice now
 * something load-bearing has been lost by omission rather than by a
 * decision: the demo-data warning, which moved to the banner slot, and
 * the escape hatch below, without which a phone user could move
 * between pages and never leave the app.
 *
 * So anything added to the rail needs a declared home here, or a
 * reason it is desktop-only. Losing the collapse control is a
 * decision; losing the way out was not.
 */
function PhoneStrip({
  nav,
  brand,
  activeHref,
  isActive,
  themeMeta,
  cycleTheme,
}: RailNavProps & { activeHref: string | null }) {
  // The phone strip is wider than the phone (the admin's is 793px at
  // 390), so on every page past the eighth icon the current page was
  // off-screen and nothing in view said where you were. Centre it.
  const stripRef = useRef<HTMLElement>(null)
  useEffect(() => {
    const strip = stripRef.current
    const current = strip?.querySelector<HTMLElement>('[aria-current="page"]')
    if (!strip || !current) return
    strip.scrollLeft =
      current.offsetLeft - (strip.clientWidth - current.offsetWidth) / 2
  }, [activeHref])
  return (
    <nav
      ref={stripRef}
      aria-label={brand}
      className="sticky top-0 z-30 flex gap-1 overflow-x-auto border-b border-[var(--x-hair)] bg-[var(--x-rail)] px-3 py-2 md:hidden"
    >
      <Link
        href="/"
        title="Back to Apps"
        aria-label="Back to Apps"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded text-[var(--x-slate)]"
      >
        <ArrowLeft className="h-[18px] w-[18px]" strokeWidth={1.5} />
      </Link>
      {/* Leaving is not navigating within, so the two do not sit flush. */}
      <span
        aria-hidden
        className="mx-1 my-1 w-px shrink-0 self-stretch bg-[var(--x-smoke)]"
      />
      {nav.map(({ href, label, icon: Icon }) => (
        <Link
          key={href}
          href={href}
          title={label}
          aria-label={label}
          aria-current={isActive(href) ? 'page' : undefined}
          className={cn(
            'flex h-9 w-9 shrink-0 items-center justify-center rounded',
            isActive(href)
              ? 'bg-[var(--x-rail-active)] text-[var(--x-ink)]'
              : 'text-[var(--x-slate)]',
          )}
        >
          <Icon className="h-[18px] w-[18px]" strokeWidth={1.5} />
        </Link>
      ))}
      <button
        type="button"
        onClick={cycleTheme}
        title={`${themeMeta.label} (click for ${themeMeta.next})`}
        className="ml-auto flex h-9 w-9 shrink-0 items-center justify-center rounded text-[var(--x-slate)]"
      >
        <themeMeta.icon className="h-[18px] w-[18px]" strokeWidth={1.5} />
      </button>
    </nav>
  )
}

/**
 * The screen a signed-in visitor gets when their groups do not admit them
 * to this app.
 *
 * It shipped twice, as one bare sentence each, in two different design
 * systems (the admin's used the site's zinc tokens and no `.rampx`, so
 * it painted the site's ground behind an app that had already resolved
 * its own theme). More to the point it was a dead end: the sentence said
 * to sign out and back in, and the page offered neither, on a route the
 * visitor cannot leave by any in-app control because the shell that
 * carries them never renders. An error message that names the remedy has
 * to also hand it over.
 */
export function AccessDenied({ app }: { app: string }) {
  return (
    <div className="rampx flex min-h-screen items-center justify-center bg-[var(--x-canvas)] p-8">
      <div className="max-w-md text-center">
        <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
          You do not have access to {app}
        </h1>
        <p className="mt-3 text-sm text-[var(--x-slate)]">
          Your account is signed in, but it is not in a group this app admits.
          If you were given access just now, sign out and back in so the new
          permissions reach your session.
        </p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          <Btn href="/" variant="primary">
            Go to your apps
          </Btn>
          <Btn href="/" variant="outline">
            Back to the site
          </Btn>
        </div>
      </div>
    </div>
  )
}

export function AdminShell({ children }: { children: ReactNode }) {
  return (
    <RailShell
      nav={RAIL}
      brand="Job AI Audit"
      rootHref="/admin"
      storageKey="job-scripts:rail"
      defaultEyebrow="Monitor"
    >
      {children}
    </RailShell>
  )
}
