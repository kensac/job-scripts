'use client'

import { useTranslations } from 'next-intl'
import { type SsoProvider, ssoStartUrl } from '@/lib/identity/client'

/** One button per single sign-on provider the instance configured. A
 *  plain link: the API answers it with a redirect to the provider. */
export function SsoButtons({
  providers,
  next,
  invite,
  divided,
}: {
  providers: SsoProvider[] | undefined
  next: string
  /** The invitation the person followed here, if any. */
  invite: string | null
  /** A rule under the buttons, when a password form follows. */
  divided: boolean
}) {
  const t = useTranslations('Auth')
  if (!providers?.length) return null
  return (
    <div
      className={
        divided
          ? 'mb-5 flex flex-col gap-2 border-b border-[var(--x-hair)] pb-5'
          : 'flex flex-col gap-2'
      }
    >
      {providers.map((p) => (
        <a
          key={p.id}
          href={ssoStartUrl(p, next, invite)}
          className="inline-flex h-8 items-center justify-center rounded border border-[var(--x-line)] px-3 text-sm text-[var(--x-ink)] hover:bg-[var(--x-rail)] [@media(hover:none)]:h-9"
        >
          {t('continueWith', { provider: p.name })}
        </a>
      ))}
    </div>
  )
}
