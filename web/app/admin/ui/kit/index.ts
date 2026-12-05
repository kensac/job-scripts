/**
 * The job apps' own component kit: everything visual they render comes
 * from here, drawing only on the .rampx tokens in admin.css. No
 * shared site components, no Tailwind dark: variants - the apps have their
 * own light/dark themes as a pure token swap in admin.css, and the site's
 * theme system cannot bleed in because nothing here participates in it.
 *
 * Grammar (from Ramp's real product UI): icon rail with soft-square active
 * states; display page headers with an eyebrow and an ash count; underlined
 * tabs with count chips; a borderless search toolbar; ledger tables with
 * hairline dividers, entity cells (name + muted subline), right-aligned
 * tabular numerals, and a bone footer strip. Semantics: indigo = act,
 * green = alive (chartreuse is retired; see admin.css), crimson = wrong.
 *
 * Import from `ui/kit`, never from a file inside it. The files only divide
 * the kit by shape so a reader can find a component.
 */

export * from './shell'
export * from './panels'
export * from './controls'
export * from './menus'
export * from './ledger'
export * from './content'
export * from './overlays'
export * from './connection'
