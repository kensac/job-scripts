import type { Metadata, Viewport } from 'next'
import { Toaster } from 'sonner'
import { AnalyticsProvider } from '@/lib/telemetry/analytics-provider'
import './globals.css'

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
}

const PUBLIC_URL = process.env.JOBTRACKER_PUBLIC_URL

export const metadata: Metadata = {
  ...(PUBLIC_URL ? { metadataBase: new URL(PUBLIC_URL) } : {}),
  title: 'Job Tracker',
  robots: { index: false, follow: false },
}

/**
 * Owns <html> and <body> and nothing that reads the request: each surface's
 * layout below it brings its own face, theme script and shell, and the
 * public lists stay statically renderable.
 */
export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      {/* Extensions such as Grammarly add attributes to <body> before React
          hydrates; this silences that one-level attribute mismatch only. */}
      <body suppressHydrationWarning className="tracking-tight antialiased">
        <AnalyticsProvider>
          {children}
          <Toaster
            position="bottom-right"
            richColors
            theme="system"
            closeButton
          />
        </AnalyticsProvider>
      </body>
    </html>
  )
}
