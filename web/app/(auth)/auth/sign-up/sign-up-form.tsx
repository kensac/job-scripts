'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { useState } from 'react'
import { LoadState, quietLink } from '@/app/admin/ui/kit'
import { safeNext, signUp } from '@/lib/identity/client'
import { EMAIL_PATTERN } from '@/lib/identity/words'
import {
  AuthForm,
  Heading,
  PASSWORD_MIN,
  TextField,
  useRefusalText,
} from '../../form'
import { useMailedToken } from '../../mailed-token'
import { enter, useSignInMethods } from '../../methods'
import { SsoButtons } from '../../sso'

export function SignUpForm() {
  const t = useTranslations('Auth')
  const refusal = useRefusalText()
  const params = useSearchParams()
  const next = safeNext(params.get('next'))
  // An invitation (`?invite=`, the link an administrator's invite mails)
  // admits this address while signups are closed, by either way in.
  const invite = useMailedToken('invite')
  const methods = useSignInMethods()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [mailed, setMailed] = useState<string | null>(null)
  // Someone sent here on the way to a page still goes to it after
  // signing in with the account they turn out to have.
  const signInHref = `/auth/sign-in${next === '/' ? '' : `?next=${encodeURIComponent(next)}`}`

  if (methods.state === 'loading') {
    return <Heading title={t('signUp.title')} />
  }
  if (methods.state === 'error') {
    return (
      <>
        <Heading title={t('signUp.title')} />
        <LoadState
          state="error"
          noun={t('signUp.methodsNoun')}
          detail={refusal(methods.error)}
        />
      </>
    )
  }
  const { first_run, password: pw, providers } = methods.methods
  const passwords = first_run || pw.enabled !== false
  if (!first_run && !pw.signup_open && !invite) {
    return (
      <>
        <Heading title={t('signUp.closedTitle')}>
          {t('signUp.closedBody')}
        </Heading>
        <Link href={signInHref} className={quietLink}>
          {t('signUp.toSignIn')}
        </Link>
      </>
    )
  }
  if (mailed) {
    return (
      <Heading title={t('signUp.mailedTitle')}>
        {t('signUp.mailedBody', { email: mailed })}
      </Heading>
    )
  }

  return (
    <>
      <Heading title={first_run ? t('setUp.title') : t('signUp.title')}>
        {first_run
          ? t('signUp.firstRun')
          : invite
            ? t('signUp.invited')
            : undefined}
      </Heading>
      {!first_run && (
        <SsoButtons
          providers={providers}
          next={next}
          invite={invite}
          divided={passwords}
        />
      )}
      {passwords && (
        <AuthForm
          label={t('signUp.action')}
          busyLabel={t('signUp.busy')}
          submit={async () => {
            const result = await signUp({
              email,
              password,
              name,
              ...(invite ? { invite } : {}),
            })
            // The instance's first account administers it, and a new
            // instance has setting up to do before anything else.
            if (result.status === 'signed_in')
              enter(first_run ? '/admin/setup' : next)
            else setMailed(email)
          }}
        >
          <TextField
            id="name"
            label={t('fields.name')}
            type="text"
            autoComplete="name"
            value={name}
            onChange={setName}
            required={false}
          />
          <TextField
            id="email"
            label={t('fields.email')}
            type="email"
            autoComplete="email"
            value={email}
            onChange={setEmail}
            pattern={EMAIL_PATTERN}
          />
          <TextField
            id="password"
            label={t('fields.password')}
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={setPassword}
            minLength={PASSWORD_MIN}
            hint={t('fields.passwordHint', { min: PASSWORD_MIN })}
          />
        </AuthForm>
      )}
      <p className="mt-5 text-sm text-[var(--x-slate)]">
        {t('signUp.haveAccount')}{' '}
        <Link href={signInHref} className={quietLink}>
          {t('signIn.action')}
        </Link>
      </p>
    </>
  )
}
