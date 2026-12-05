/**
 * Loose equality for company names, used ONLY to decide whether to print
 * one string or two.
 *
 * It never asserts a mismatch. "Tesla" and "Tesla, Inc." differ as strings
 * and not in fact, so a surface showing what the classifier read beside
 * what it matched prints both when they differ and one when they agree,
 * and lets the reader judge. Claiming a disagreement this cannot actually
 * detect would be the same failure as any other confident wrong label.
 */
export function sameCompanyish(
  a: string | null | undefined,
  b: string | null | undefined,
): boolean {
  if (!a || !b) return false
  const norm = (s: string) =>
    s
      .toLowerCase()
      .replace(/[.,]/g, '')
      .replace(/\b(inc|llc|ltd|corp|corporation|co)\b/g, '')
      .replace(/\s+/g, ' ')
      .trim()
  return norm(a) === norm(b)
}
