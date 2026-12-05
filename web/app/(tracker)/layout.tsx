import type { Metadata } from 'next'
import { Inter_Tight } from 'next/font/google'
import '@/app/admin/ui/admin.css'
import { THEME_INIT_SCRIPT } from '@/app/admin/ui/theme-init'

// Same face as the admin: the two job apps share one presentation layer.
// Auth lives in the (app) group's layout so /job-tracker/unsubscribe can
// work from a logged-out email click; every real app screen is inside
// (app) and stays gated.
const interTight = Inter_Tight({
  subsets: ['latin'],
  weight: 'variable',
})

export const metadata: Metadata = {
  title: 'Job Tracker',
  description: 'Multi-user job application tracker',
  robots: { index: false, follow: false },
}

export default function JobTrackerRootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <div className={interTight.className}>
      <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      {children}
    </div>
  )
}
