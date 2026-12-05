'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { useState } from 'react'
import { quietLink } from '@/app/admin/ui/kit'
import { confirmPasswordReset } from '@/lib/identity/client'
import { AuthForm, Heading, PASSWORD_MIN, TextField } from '../../form'

export function ResetPassword() {
  const t = useTranslations('Auth')
  const token = useSearchParams().get('token')
  const [password, setPassword] = useState('')
  const [done, setDone] = useState(false)
  if (!token) {
    return (
      <>
        <Heading title={t('incompleteLink')}>
          {t('resetPassword.incomplete')}
        </Heading>
        <Link href="/auth/forgot-password" className={quietLink}>
          {t('resetPassword.newLink')}
        </Link>
      </>
    )
  }
  if (done) {
    return (
      <>
        <Heading title={t('resetPassword.doneTitle')}>
          {t('resetPassword.doneBody')}
        </Heading>
        <Link href="/auth/sign-in" className={quietLink}>
          {t('signIn.action')}
        </Link>
      </>
    )
  }
  return (
    <>
      <Heading title={t('resetPassword.title')} />
      <AuthForm
        label={t('resetPassword.action')}
        busyLabel={t('resetPassword.busy')}
        submit={async () => {
          await confirmPasswordReset(token, password)
          setDone(true)
        }}
      >
        <TextField
          id="password"
          label={t('fields.newPassword')}
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={setPassword}
          minLength={PASSWORD_MIN}
          hint={t('fields.passwordHint', { min: PASSWORD_MIN })}
        />
      </AuthForm>
    </>
  )
}
