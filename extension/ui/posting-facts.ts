// A posting's facts in the words the popup and the panel show them.

export interface PayFacts {
  comp_min?: number | null;
  comp_max?: number | null;
  comp_text?: string | null;
  comp_currency?: string | null;
  comp_period?: string | null;
}

const PERIOD: Record<string, string> = {
  hourly: "an hour",
  daily: "a day",
  weekly: "a week",
  biweekly: "every two weeks",
  semimonthly: "twice a month",
  monthly: "a month",
  yearly: "a year",
  one_time: "one time",
};

// The derived range when there is one, compact ("$120K–$150K a year"); the
// posting's own words when the derivation found no number; nothing otherwise.
export function formatPay(pay: PayFacts): string {
  const { comp_min: low, comp_max: high, comp_currency: currency, comp_period: period } = pay;
  if (low == null && high == null) return pay.comp_text?.trim() || "";
  let money: (n: number) => string;
  try {
    const format = new Intl.NumberFormat(undefined, {
      style: currency ? "currency" : "decimal",
      currency: currency || undefined,
      notation: "compact",
      maximumFractionDigits: 1,
    });
    money = (n) => format.format(n);
  } catch {
    money = (n) => `${currency ? `${currency} ` : ""}${n}`;
  }
  const range = low != null && high != null && low !== high ? `${money(low)}–${money(high)}` : money((low ?? high) as number);
  return period && PERIOD[period] ? `${range} ${PERIOD[period]}` : range;
}

// "today", "3 days ago", "2 weeks ago": how long a posting has been up.
export function formatAge(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  const days = Math.floor((now - then) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 14) return `${days} days ago`;
  if (days < 60) return `${Math.floor(days / 7)} weeks ago`;
  return `${Math.floor(days / 30)} months ago`;
}

export function formatPlaces(locations: string[] | null | undefined): string {
  const places = (locations || []).filter(Boolean);
  if (places.length <= 2) return places.join(" · ");
  return `${places.slice(0, 2).join(" · ")} +${places.length - 2}`;
}
