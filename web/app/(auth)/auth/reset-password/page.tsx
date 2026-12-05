import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { ResetPassword } from './reset-password'

export async function generateMetadata() {
  const t = await getTranslations('Auth')
  return { title: t('resetPassword.title') }
}

/** Opened from the link the API mails (#1847), which posts the token back. */
export default function Page() {
  return (
    <Suspense>
      <ResetPassword />
    </Suspense>
  )
}
