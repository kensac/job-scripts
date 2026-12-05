import type { Metadata } from 'next'
import { Inter_Tight } from 'next/font/google'
import '@/app/admin/ui/admin.css'
import { THEME_INIT_SCRIPT } from '@/app/admin/ui/theme-init'

const interTight = Inter_Tight({ subsets: ['latin'], weight: 'variable' })

export const metadata: Metadata = {
  robots: { index: false, follow: false },
}

/** Signing in, up, and the pages mailed links open: one narrow column on
 *  the same tokens and face as the apps they lead into. */
export default function AuthLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <div className={interTight.className}>
      <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      <main className="rampx flex min-h-screen items-start justify-center bg-[var(--x-canvas)] px-4 py-16 sm:items-center sm:py-8">
        <div className="w-full max-w-sm rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)] p-6">
          {children}
        </div>
      </main>
    </div>
  )
}
