'use client'

import { useTranslations } from 'next-intl'
import { useState } from 'react'
import { Btn, Input, LabeledField, Notice } from '@/app/admin/ui/kit'
import { AuthError } from '@/lib/identity/client'

/** The refusals this app words itself; any other is shown in the API's
 *  own sentence. The sign-in page also receives the single sign-on codes
 *  as `?error=` from the API's redirect. */
const WORDED = [
  'EMAIL_TAKEN',
  'EMAIL_UNVERIFIED',
  'IDENTITY_TAKEN',
  'INVALID_CREDENTIALS',
  'LINK_INVALID',
  'MAIL_NOT_CONFIGURED',
  'NETWORK',
  'NOT_IN_USER_GROUP',
  'PASSWORD_LOGIN_DISABLED',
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
      return e.message.charAt(0).toUpperCase() + e.message.slice(1)
    }
    return t('unknown')
  }
}

export function Heading({
  title,
  children,
}: {
  title: string
  children?: React.ReactNode
}) {
  return (
    <div className="mb-5">
      <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
        {title}
      </h1>
      {children && (
        <p className="mt-2 text-sm text-[var(--x-slate)]">{children}</p>
      )}
    </div>
  )
}

export function TextField({
  id,
  label,
  type,
  autoComplete,
  value,
  onChange,
  hint,
  required = true,
  minLength,
}: {
  id: string
  label: string
  type: 'email' | 'password' | 'text'
  autoComplete: string
  value: string
  onChange: (v: string) => void
  hint?: string
  required?: boolean
  minLength?: number
}) {
  return (
    <LabeledField label={label} htmlFor={id} hint={hint}>
      <Input
        id={id}
        name={id}
        type={type}
        autoComplete={autoComplete}
        required={required}
        minLength={minLength}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full"
      />
    </LabeledField>
  )
}

/** The API's floor for a new password (api.accounts.passwords). */
export const PASSWORD_MIN = 8

/**
 * A form whose one action is a call to the API. What the person typed
 * stays in the fields when the call is refused, and the refusal is shown
 * beside the button.
 */
export function AuthForm({
  submit,
  label,
  busyLabel,
  children,
}: {
  submit: () => Promise<void>
  label: string
  busyLabel: string
  children?: React.ReactNode
}) {
  const refusal = useRefusalText()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={async (e) => {
        e.preventDefault()
        setBusy(true)
        setError(null)
        try {
          await submit()
        } catch (err) {
          setError(refusal(err))
        } finally {
          setBusy(false)
        }
      }}
    >
      {children}
      {error && (
        <Notice tone="danger">
          <span role="alert">{error}</span>
        </Notice>
      )}
      <Btn type="submit" variant="primary" disabled={busy}>
        {busy ? busyLabel : label}
      </Btn>
    </form>
  )
}
