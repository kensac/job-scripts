'use client'

import { useTranslations } from 'next-intl'
import { AuthError } from './client'

/** The API's floor for a new password (api.accounts.passwords). */
export const PASSWORD_MIN = 8

/** The API's test of an email address (SignupBody), so the browser refuses
 *  what the API would, in the page's words rather than its regex. */
export const EMAIL_PATTERN = '[^@\\s]+@[^@\\s]+\\.[^@\\s]+'

/** The refusals this app words itself; any other is shown in the API's
 *  own sentence. The sign-in page also receives the single sign-on codes
 *  as `?error=` from the API's redirect. */
const WORDED = [
  'EMAIL_TAKEN',
  'EMAIL_UNVERIFIED',
  'IDENTITY_TAKEN',
  'INVALID_CREDENTIALS',
  'INVITE_INVALID',
  'LINK_INVALID',
  'MAIL_NOT_CONFIGURED',
  'NETWORK',
  'NOT_IN_USER_GROUP',
  'PASSWORD_LOGIN_DISABLED',
  'PROVIDER_MISCONFIGURED',
  'PROVIDER_REFUSED',
  'PROVIDER_UNAVAILABLE',
  'SIGNUPS_DISABLED',
  'SIGN_IN_EXPIRED',
  'TOO_MANY_ATTEMPTS',
] as const
type Worded = (typeof WORDED)[number]

function worded(code: string): code is Worded {
  return (WORDED as readonly string[]).includes(code)
}

/** The words for a refusal, by its code. */
export function useRefusalText(): (e: unknown) => string {
  const t = useTranslations('AuthErrors')
  return (e) => {
    if (typeof e === 'string') return worded(e) ? t(e) : t('unknown')
    if (e instanceof AuthError) {
      if (worded(e.code)) return t(e.code)
      // FastAPI's own validation sentence names its regex; say it plainly.
      if (e.code === 'INVALID' && e.field === 'email') return t('INVALID_EMAIL')
      if (e.code === 'INVALID' && e.field?.endsWith('password')) {
        return t('INVALID_PASSWORD', { min: PASSWORD_MIN })
      }
      return e.message.charAt(0).toUpperCase() + e.message.slice(1)
    }
    return t('unknown')
  }
}
