import { Btn } from '@/app/admin/ui/kit'

/**
 * One page for both an unknown slug and an unpublished board. The API
 * answers the two identically on purpose, and saying which one this is
 * would undo that.
 */
export default function JobListNotFound() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center p-8">
      <div className="max-w-sm text-center">
        <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
          No such list
        </h1>
        <p className="mt-3 text-sm text-[var(--x-slate)]">
          This list does not exist, or it is not published yet.
        </p>
        <Btn href="/lists" variant="primary" className="mt-4">
          See the lists
        </Btn>
      </div>
    </div>
  )
}
