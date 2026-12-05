'use client'

import Link from 'next/link'
import { useTranslations } from 'next-intl'
import { useState } from 'react'
import { quietLink } from '@/app/admin/ui/kit'
import { requestPasswordReset } from '@/lib/identity/client'
import { AuthForm, Heading, TextField } from '../../form'

export function ForgotPassword() {
  const t = useTranslations('Auth')
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  if (sent) {
    return (
      <>
        <Heading title={t('forgotPassword.sentTitle')}>
          {t('forgotPassword.sentBody', { email })}
        </Heading>
        <Link href="/auth/sign-in" className={quietLink}>
          {t('forgotPassword.back')}
        </Link>
      </>
    )
  }
  return (
    <>
      <Heading title={t('forgotPassword.title')}>
        {t('forgotPassword.body')}
      </Heading>
      <AuthForm
        label={t('forgotPassword.action')}
        busyLabel={t('forgotPassword.busy')}
        submit={async () => {
          await requestPasswordReset(email)
          setSent(true)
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
      </AuthForm>
    </>
  )
}
