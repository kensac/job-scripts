import type { ReactNode } from 'react'
import { Inter_Tight } from 'next/font/google'
import '@/app/admin/ui/admin.css'
import { THEME_INIT_SCRIPT } from '@/app/admin/ui/theme-init'

const interTight = Inter_Tight({ subsets: ['latin'], weight: 'variable' })

/**
 * The public board's own shell.
 *
 * It deliberately does NOT sit under `app/(site)`. A job board that opens
 * inside a personal site's header, nav and footer reads as a page ABOUT
 * someone rather than a board you came to use, and the first version
 * shipped exactly that way. This is the same presentation layer as the
 * internal board with fewer features: the same tokens, the same type, the
 * same ledger, and none of the portfolio chrome.
 *
 * Theme resolves pre-paint from the same `rampx-theme` key the job apps
 * use, so a visitor who has been inside the tracker sees the theme they
 * chose, and everyone else follows the system.
 */
export default function JobListsLayout({ children }: { children: ReactNode }) {
  return (
    <div className={interTight.className}>
      <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      <div className="rampx min-h-screen bg-[var(--x-canvas)]">
        {/* Edge to edge on a phone, where a framed card spent 40px of 375 on margins. The same content column the job apps' shell gives every page,
            so the board sits on the canvas exactly where the internal one
            does. No masthead: on the internal board the grid IS the page,
            and a title bar above it was the thing that made this read as
            a website with a table on it. */}
        <div className="mx-auto max-w-[1760px] md:px-5 md:py-5">{children}</div>
      </div>
    </div>
  )
}
