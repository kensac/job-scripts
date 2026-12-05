import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { SignInForm } from './sign-in-form'

export async function generateMetadata() {
  const t = await getTranslations('Auth')
  return { title: t('signIn.title') }
}

/** The page the API's single sign-on sends a failure back to, as
 *  `?error=<code>` (#1873), and where a signed-out visitor is sent with
 *  `?next=<path>`. */
export default function SignInPage() {
  return (
    <Suspense>
      <SignInForm />
    </Suspense>
  )
}
