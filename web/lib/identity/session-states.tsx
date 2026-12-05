import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Btn } from '@/app/admin/ui/kit'
import { ToSignIn } from './to-sign-in'

/**
 * What a gated layout shows when it has no signed-in person to show the
 * app to. Signed out and "could not find out" are different claims
 * (frontend.md, the four states): only the first asks someone to sign in,
 * and the second never pretends they are signed out.
 */
function Centered({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <div className="rampx flex min-h-screen items-center justify-center bg-[var(--x-canvas)] p-8">
      <div className="max-w-md text-center">
        <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
          {title}
        </h1>
        {children}
      </div>
    </div>
  )
}

export async function SessionUnavailable({ message }: { message: string }) {
  const t = await getTranslations('Session')
  return (
    <Centered title={t('unavailable.title')}>
      <p className="mt-3 text-sm text-[var(--x-slate)]">
        {t('unavailable.body', { message })}
      </p>
    </Centered>
  )
}

export async function SignedOut() {
  const t = await getTranslations('Session')
  return (
    <Centered title={t('signedOut.title')}>
      <p className="mt-3 text-sm text-[var(--x-slate)]">
        {t('signedOut.body')}
      </p>
      <Suspense>
        <ToSignIn />
      </Suspense>
    </Centered>
  )
}

export async function NotAnAdmin() {
  const t = await getTranslations('Session')
  return (
    <Centered title={t('notAdmin.title')}>
      <p className="mt-3 text-sm text-[var(--x-slate)]">{t('notAdmin.body')}</p>
      <div className="mt-4 flex justify-center">
        <Btn href="/" variant="primary">
          {t('notAdmin.toBoard')}
        </Btn>
      </div>
    </Centered>
  )
}
