'use client'

import { useState } from 'react'
import { Btn, Input, LabeledField, Notice } from '@/app/admin/ui/kit'
import { useRefusalText } from '@/lib/identity/words'

export { PASSWORD_MIN, useRefusalText } from '@/lib/identity/words'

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
  pattern,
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
  pattern?: string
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
        pattern={pattern}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full"
      />
    </LabeledField>
  )
}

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
