'use client'

import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { useEffect } from 'react'
import { Btn } from '@/app/admin/ui/kit'

/** Sends a signed-out visitor to sign in, and back to this page after.
 *  The link is there for the moment before the replace, and for a browser
 *  with scripts off. */
export function ToSignIn() {
  const t = useTranslations('Session')
  const router = useRouter()
  const path = usePathname()
  const query = useSearchParams().toString()
  const here = query ? `${path}?${query}` : path
  const href = `/auth/sign-in${here === '/' ? '' : `?next=${encodeURIComponent(here)}`}`
  useEffect(() => router.replace(href), [router, href])
  return (
    <div className="mt-4 flex justify-center">
      <Btn href={href} variant="primary">
        {t('signedOut.action')}
      </Btn>
    </div>
  )
}
