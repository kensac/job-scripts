import type { Metadata, Viewport } from 'next'
import { NextIntlClientProvider } from 'next-intl'
import { getLocale, getTranslations } from 'next-intl/server'
import { Toaster } from 'sonner'
import { AnalyticsProvider } from '@/lib/telemetry/analytics-provider'
import './globals.css'

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
}

/** Read when a page renders, not when the module loads, so a container
 *  takes the instance URL from its environment. A page prerendered at
 *  build carries the build's value until it next revalidates. */
export async function generateMetadata(): Promise<Metadata> {
  const publicUrl = process.env.JOBTRACKER_PUBLIC_URL
  const t = await getTranslations('Meta')
  return {
    ...(publicUrl ? { metadataBase: new URL(publicUrl) } : {}),
    title: t('title'),
    robots: { index: false, follow: false },
  }
}

/**
 * Owns <html> and <body> and nothing that reads the request: each surface's
 * layout below it brings its own face, theme script and shell, and the
 * public lists stay statically renderable.
 */
export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const locale = await getLocale()
  return (
    <html lang={locale} suppressHydrationWarning>
      {/* Extensions such as Grammarly add attributes to <body> before React
          hydrates; this silences that one-level attribute mismatch only. */}
      <body suppressHydrationWarning className="tracking-tight antialiased">
        <NextIntlClientProvider>
          <AnalyticsProvider>
            {children}
            <Toaster
              position="bottom-right"
              richColors
              theme="system"
              closeButton
            />
          </AnalyticsProvider>
        </NextIntlClientProvider>
      </body>
    </html>
  )
}
