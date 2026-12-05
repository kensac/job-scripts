import { getTranslations } from 'next-intl/server'
import { ForgotPassword } from './forgot-password'

export async function generateMetadata() {
  const t = await getTranslations('Auth')
  return { title: t('forgotPassword.title') }
}

export default function Page() {
  return <ForgotPassword />
}
