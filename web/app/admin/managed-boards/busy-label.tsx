/** Both labels in one grid cell, the idle one invisible, so the button
 *  keeps the wider label's width while it is busy. */
export function BusyLabel({
  busy,
  idle,
  active,
}: {
  busy: boolean
  idle: string
  active: string
}) {
  return (
    <span className="grid">
      <span className={`[grid-area:1/1] ${busy ? 'invisible' : ''}`}>
        {idle}
      </span>
      <span className={`[grid-area:1/1] ${busy ? '' : 'invisible'}`}>
        {active}
      </span>
    </span>
  )
}
