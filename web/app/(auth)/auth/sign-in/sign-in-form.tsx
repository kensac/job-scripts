'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { useEffect, useState } from 'react'
import { Notice, quietLink } from '@/app/admin/ui/kit'
import { safeNext, signIn, ssoStartUrl } from '@/lib/identity/client'
import { AuthForm, Heading, TextField, useRefusalText } from '../../form'
import { enter, useSignInMethods } from '../../methods'
import { SsoButtons } from '../../sso'

export function SignInForm() {
  const t = useTranslations('Auth')
  const refusal = useRefusalText()
  const params = useSearchParams()
  const next = safeNext(params.get('next'))
  // An administrator's way to the password form when the instance signs
  // everyone else in through a provider.
  const direct = params.get('direct') === '1'
  const ssoError = params.get('error')
  const methods = useSignInMethods()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const loaded = methods.state === 'loaded' ? methods.methods : null
  const nextQuery = next === '/' ? '' : `?next=${encodeURIComponent(next)}`

  const autoTo =
    loaded && !direct && !ssoError && loaded.auto_redirect
      ? loaded.providers?.find((p) => p.id === loaded.auto_redirect)
      : undefined
  useEffect(() => {
    if (autoTo) window.location.replace(ssoStartUrl(autoTo, next, null))
  }, [autoTo, next])

  if (loaded?.first_run) {
    return (
      <>
        <Heading title={t('setUp.title')}>{t('setUp.body')}</Heading>
        <Link href="/auth/sign-up" className={quietLink}>
          {t('setUp.action')}
        </Link>
      </>
    )
  }
  if (autoTo) {
    return (
      <Heading title={t('signIn.redirecting', { provider: autoTo.name })} />
    )
  }

  const passwords = direct || loaded?.password.enabled !== false
  return (
    <>
      <Heading title={t('signIn.title')} />
      {ssoError && (
        <Notice tone="danger" className="mb-5">
          <span role="alert">{refusal(ssoError)}</span>
        </Notice>
      )}
      <SsoButtons
        providers={loaded?.providers}
        next={next}
        invite={null}
        divided={passwords}
      />
      {passwords && (
        <AuthForm
          label={t('signIn.action')}
          busyLabel={t('signIn.busy')}
          submit={async () => {
            await signIn({ email, password })
            enter(next)
          }}
        >
          <TextField
            id="email"
            label={t('fields.email')}
            type="email"
            autoComplete="email"
            value={email}
            onChange={setEmail}
          />
          <TextField
            id="password"
            label={t('fields.password')}
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={setPassword}
          />
        </AuthForm>
      )}
      {methods.state === 'error' && (
        <Notice tone="warn" className="mt-4">
          {t('signIn.methodsUnavailable', {
            reason: refusal(methods.error),
          })}
        </Notice>
      )}
      <div className="mt-5 flex flex-col gap-2 text-sm text-[var(--x-slate)]">
        {passwords && loaded?.password.password_reset && (
          <Link href="/auth/forgot-password" className={quietLink}>
            {t('signIn.forgot')}
          </Link>
        )}
        {loaded?.password.signup_open && (
          <span>
            {t('signIn.new')}{' '}
            <Link href={`/auth/sign-up${nextQuery}`} className={quietLink}>
              {t('signIn.create')}
            </Link>
          </span>
        )}
        {loaded && !loaded.password.signup_open && (
          <span>{t('signIn.byInvitation')}</span>
        )}
      </div>
    </>
  )
}
