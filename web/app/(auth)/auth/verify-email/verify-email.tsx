'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useTranslations } from 'next-intl'
import { quietLink } from '@/app/admin/ui/kit'
import { verifyEmail } from '@/lib/identity/client'
import { AuthForm, Heading } from '../../form'
import { enter } from '../../methods'

/**
 * Confirming takes a click, not a page load: mail clients and link
 * scanners open emailed links on their own, and a page that confirmed on
 * render would sign their fetch in.
 */
export function VerifyEmail() {
  const t = useTranslations('Auth')
  const token = useSearchParams().get('token')
  if (!token) {
    return (
      <>
        <Heading title={t('incompleteLink')}>
          {t('verifyEmail.incomplete')}
        </Heading>
        <Link href="/auth/sign-in" className={quietLink}>
          {t('signIn.action')}
        </Link>
      </>
    )
  }
  return (
    <>
      <Heading title={t('verifyEmail.title')}>{t('verifyEmail.body')}</Heading>
      <AuthForm
        label={t('verifyEmail.action')}
        busyLabel={t('verifyEmail.busy')}
        submit={async () => {
          await verifyEmail(token)
          enter('/')
        }}
      />
    </>
  )
}
