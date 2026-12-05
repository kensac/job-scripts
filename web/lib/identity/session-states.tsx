import { Btn } from '@/app/admin/ui/kit'

/**
 * What a gated layout shows when it has no signed-in person to show the
 * app to. Signed out and "could not find out" are different claims
 * (frontend.md, the four states): only the first asks someone to sign in,
 * and the second never pretends they are signed out.
 */
function Centered({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <div className="rampx flex min-h-screen items-center justify-center bg-[var(--x-canvas)] p-8">
      <div className="max-w-md text-center">
        <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
          {title}
        </h1>
        {children}
      </div>
    </div>
  )
}

export function SessionUnavailable({ message }: { message: string }) {
  return (
    <Centered title="Could not reach the tracker">
      <p className="mt-3 text-sm text-[var(--x-slate)]">
        The tracker could not say who is signed in just now ({message}). Nothing
        about your account changed; reload in a minute.
      </p>
    </Centered>
  )
}

export function SignedOut() {
  return (
    <Centered title="Sign in to continue">
      <p className="mt-3 text-sm text-[var(--x-slate)]">
        This page belongs to an account, and this browser is not signed in.
      </p>
    </Centered>
  )
}

export function NotAnAdmin() {
  return (
    <Centered title="Administrators only">
      <p className="mt-3 text-sm text-[var(--x-slate)]">
        Your account is signed in, and the tracker does not hold it to be an
        administrator of this instance.
      </p>
      <div className="mt-4 flex justify-center">
        <Btn href="/" variant="primary">
          Go to your board
        </Btn>
      </div>
    </Centered>
  )
}
