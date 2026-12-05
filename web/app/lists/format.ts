import type { PublicCompensation } from '@/lib/jobs/lists/types'

/**
 * Render compensation from whatever fields the API actually sent. `text` is
 * the human string the API supplies when it has one; otherwise the
 * structured fields (minimum/maximum/currency/period/basis) are assembled
 * into one. A field the API never sent is absent here too, so a board with
 * no compensation data renders nothing rather than a dash or a zero: a
 * value never supplied is not a measurement.
 */
export function formatCompensation(comp: PublicCompensation): string | null {
  if (comp.text) return comp.text

  const { minimum, maximum, currency, period, basis } = comp
  if (minimum == null && maximum == null) return null

  const fmt = (n: number) => {
    if (!currency) return n.toLocaleString()
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency,
        maximumFractionDigits: 0,
      }).format(n)
    } catch {
      // Not every string the API could send is a currency Intl recognises.
      return `${currency} ${n.toLocaleString()}`
    }
  }

  let range: string
  if (minimum != null && maximum != null && minimum !== maximum) {
    range = `${fmt(minimum)} - ${fmt(maximum)}`
  } else if (minimum != null && maximum != null) {
    range = fmt(minimum)
  } else if (minimum != null) {
    range = `${fmt(minimum)}+`
  } else {
    range = `Up to ${fmt(maximum as number)}`
  }

  const suffix = [period, basis].filter(Boolean).join(', ')
  return suffix ? `${range} / ${suffix}` : range
}
