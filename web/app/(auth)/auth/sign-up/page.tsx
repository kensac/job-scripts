import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { SignUpForm } from './sign-up-form'

export async function generateMetadata() {
  const t = await getTranslations('Auth')
  return { title: t('signUp.title') }
}

export default function SignUpPage() {
  return (
    <Suspense>
      <SignUpForm />
    </Suspense>
  )
}
