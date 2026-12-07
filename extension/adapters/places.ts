import { alternatives } from "./alternatives";
import type { Profile } from "./types";

// Which of a place search's results is where the person lives.
//
// A location box searches the world's places and lists what it found in the
// geocoder's order, which is not the person's: "Jersey City" lists Jersey
// City, New Jersey and Jersey City, Wisconsin, and "Portland" both Oregon's
// and Maine's. Taking the first result, or the first that merely names the
// city, took whichever the geocoder ranked first, so one form chose the
// person's state and the next another. A result is the person's place when
// its own name is the place typed and nothing after it names a different
// state, province or country than the person's; among those the one naming
// most of the person's place wins, and only a true tie falls to the page's
// order. "NJ" and "New Jersey", "US", "USA" and "United States" are one
// place each.

const US_STATES: Record<string, string> = {
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado", CT: "Connecticut",
  DE: "Delaware", FL: "Florida", GA: "Georgia", HI: "Hawaii", ID: "Idaho", IL: "Illinois", IN: "Indiana", IA: "Iowa",
  KS: "Kansas", KY: "Kentucky", LA: "Louisiana", ME: "Maine", MD: "Maryland", MA: "Massachusetts", MI: "Michigan",
  MN: "Minnesota", MS: "Mississippi", MO: "Missouri", MT: "Montana", NE: "Nebraska", NV: "Nevada", NH: "New Hampshire",
  NJ: "New Jersey", NM: "New Mexico", NY: "New York", NC: "North Carolina", ND: "North Dakota", OH: "Ohio",
  OK: "Oklahoma", OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina", SD: "South Dakota",
  TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia", WA: "Washington", WV: "West Virginia",
  WI: "Wisconsin", WY: "Wyoming", DC: "District of Columbia", PR: "Puerto Rico",
};
const CA_PROVINCES: Record<string, string> = {
  AB: "Alberta", BC: "British Columbia", MB: "Manitoba", NB: "New Brunswick", NL: "Newfoundland and Labrador",
  NS: "Nova Scotia", NT: "Northwest Territories", NU: "Nunavut", ON: "Ontario", PE: "Prince Edward Island",
  QC: "Quebec", SK: "Saskatchewan", YT: "Yukon",
};
// Country names the region list does not spell the way forms do.
const COUNTRY_ALIASES: Record<string, string> = {
  usa: "US", "united states of america": "US", america: "US",
  uk: "GB", "great britain": "GB", england: "GB", scotland: "GB", wales: "GB", "northern ireland": "GB",
  korea: "KR", "republic of korea": "KR", "czech republic": "CZ", holland: "NL", uae: "AE", turkey: "TR",
};

/** Case, accents, periods and spacing aside: "U.S.A." is "usa", "Québec" is "quebec". */
const norm = (s: string) =>
  s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[.'’]/g, "").replace(/[^a-z0-9]+/g, " ").trim();

let regions: Map<string, string[]> | null = null;
/** Every name a state, province or country goes by, to the keys it stands for. */
function regionKeys(): Map<string, string[]> {
  if (regions) return regions;
  const map = new Map<string, string[]>();
  const add = (name: string, key: string) => {
    const n = norm(name);
    if (!n) return;
    const keys = map.get(n) || [];
    if (!keys.includes(key)) keys.push(key);
    map.set(n, keys);
  };
  for (const [code, name] of Object.entries(US_STATES)) {
    add(code, `state:US-${code}`);
    add(name, `state:US-${code}`);
  }
  for (const [code, name] of Object.entries(CA_PROVINCES)) {
    add(code, `state:CA-${code}`);
    add(name, `state:CA-${code}`);
  }
  const named = new Intl.DisplayNames(["en"], { type: "region" });
  const A = "A".charCodeAt(0);
  for (let i = 0; i < 26; i++) {
    for (let j = 0; j < 26; j++) {
      const code = String.fromCharCode(A + i, A + j);
      let name: string | undefined;
      try {
        name = named.of(code);
      } catch {
        name = undefined;
      }
      if (!name || name === code) continue;
      add(code, `country:${code}`);
      add(name, `country:${code}`);
    }
  }
  for (const [alias, code] of Object.entries(COUNTRY_ALIASES)) add(alias, `country:${code}`);
  regions = map;
  return map;
}

// A part of a place's name ("Jersey City", "NJ", "United States") as the
// keys it matches on: its own words, and the region it may stand for. "CA"
// is California and Canada both; "Georgia" a state and a country.
type Part = { text: string; regions: string[] };
const part = (s: string): Part => {
  const text = norm(s);
  return { text, regions: regionKeys().get(text) || [] };
};
const parts = (s: string) => String(s || "").split(",").map((p) => p.trim()).filter(Boolean).map(part);
const same = (a: Part, b: Part) => a.text === b.text || a.regions.some((k) => b.regions.includes(k));

// The country a state or province is in.
const countryOf = (key: string) => (key.startsWith("state:") ? `country:${key.slice(6, 8)}` : null);

/**
 * The person's place the typed text stands for, from its own parts on up:
 * "Jersey City" typed from "Jersey City, NJ, United States | Jersey City | NJ"
 * is Jersey City, NJ, United States, and so is a bare city whose profile
 * names its state and country.
 */
function placeFor(want: string, value: unknown, profile: Profile | null | undefined): Part[] {
  const own = parts(want);
  if (!own.length) return own;
  const head = own[0]!;
  const sources = alternatives(value).map(parts);
  const home = profile ? [profile.city, profile.state, profile.country].filter((p): p is string => typeof p === "string" && !!p.trim()) : [];
  if (home.length) sources.push(home.map(part));
  const out = [...own];
  for (const source of sources) {
    const at = source.findIndex((p) => same(p, head));
    if (at < 0) continue;
    for (const p of source.slice(at + 1)) if (!out.some((q) => same(q, p))) out.push(p);
  }
  return out;
}

/**
 * The person's place for the text typed into a place search. `value` is the
 * whole answer, alternatives and all; `want` the alternative typed.
 * `best` is the result that is the person's place, or null when none is;
 * `elsewhere` says a result names a state, province or country the person's
 * place is not in.
 */
export function placeMatcher(value: unknown, want: string, profile?: Profile | null) {
  const place = placeFor(want, value, profile);
  const head = place[0];
  const above = place.slice(1);
  // The regions the person's place is in. A state says its country.
  const states = above.flatMap((p) => p.regions.filter((k) => k.startsWith("state:")));
  const countries = [
    ...above.flatMap((p) => p.regions.filter((k) => k.startsWith("country:"))),
    ...states.map(countryOf).filter((k): k is string => !!k),
  ];
  const constrained = (key: string) => (key.startsWith("state:") ? states.length > 0 : countries.length > 0);
  const known = (key: string) => states.includes(key) || countries.includes(key);
  // A part naming only regions the person's place is not in: Wisconsin for
  // a New Jersey city, Canada for London, United Kingdom.
  const away = (p: Part) => p.regions.length > 0 && p.regions.every((k) => constrained(k) && !known(k));
  const elsewhere = (name: string) => parts(name).slice(1).some(away);
  function best<T>(options: T[], text: (option: T) => string): T | null {
    if (!head) return null;
    let found: T | null = null;
    let score = -1;
    for (const option of options) {
      const named = parts(text(option));
      if (!named.length || !same(named[0]!, head)) continue;
      const rest = named.slice(1);
      if (rest.some(away)) continue;
      const says = rest.filter((p) => above.some((q) => same(p, q))).length;
      if (says > score) {
        found = option;
        score = says;
      }
    }
    return found;
  }
  return { best, elsewhere };
}

/** The search result that is the person's place for the text typed, or null. */
export function bestPlace<T>(options: T[], text: (option: T) => string, value: unknown, want: string, profile?: Profile | null): T | null {
  return placeMatcher(value, want, profile).best(options, text);
}
