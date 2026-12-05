import type { ReactNode } from 'react'

/**
 * One setting: what it does on the left, its control on the right, and
 * anything the setting needs to say about its current state underneath.
 * Rows stack inside a Panel, divided by hairlines; at phone width the
 * control drops under the description.
 */
export function SettingRow({
  title,
  description,
  control,
  children,
}: {
  title: string
  description: ReactNode
  control?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="border-t border-[var(--x-hair)] py-3 first:border-t-0 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1 basis-64">
          <h3 className="text-sm text-[var(--x-ink)]">{title}</h3>
          <p className="mt-1 text-xs text-[var(--x-slate)]">{description}</p>
        </div>
        {control && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {control}
          </div>
        )}
      </div>
      {children}
    </div>
  )
}
