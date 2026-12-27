# Job apps: design and preference rules

Prescriptive reference for any UI work in `app/admin/` (the admin) and
`app/(tracker)/` (the user app) - one presentation layer, two apps. Read
before touching either; these rules came out of the review cycles and are not
up for silent renegotiation.

## The system (Ramp surfaces × Stripe voice)

**Tokens** (all in `ui/admin.css`, `.rampx` scope; never hardcode a hex in a
page when a token exists). Each token has a light and a dark value:

| Token | Light | Dark | Meaning |
|---|---|---|---|
| `--x-canvas` | `#f4f2f0` | `#171512` | page background (bone / warm near-black) |
| `--x-card` / `--x-wash` | `#fff` / `#f7f6f4` | `#201e1a` / `#282520` | card / hover-and-track wash |
| `--x-hair` / `--x-smoke` / `--x-ash` | `#e0ddd9` / `#d6d4d1` / `#6a6865` | `#3a3731` / `#55504a` / `#a09a8f` | structural hairline (panel edge, row divider) / scrollbars and fills / faint text (ash is text: it must clear 4.5:1 on every ground it labels, band included) |
| `--x-rule` | `#87847f` | `#7a736a` | the line that IDENTIFIES something: a control's border, `quietLink`'s dotted underline. >= 3:1 on every ground in both themes (WCAG 1.4.11). Never a divider, never text |
| `--x-ink` / `--x-slate` | `#1f1e1c` / `#5d5b58` | `#ebe7e0` / `#b6afa4` | text / secondary text |
| `--x-accent` | `#533afd` | `#9c8cff` | indigo: **you can act** (primary buttons, links, focus) |
| `--x-on-accent` | `#fff` | `#171512` | text on a solid accent/danger fill (white on dark's brightened fills fails AA) |
| `--x-good` = `--x-live` | `#1c7250` | `#3fbf7d` | green: **success / healthy / live** (passed, done, active, running) |
| `--x-danger` | `#b42318` | `#f08075` | crimson: **wrong** (failed, rejected, destructive confirm) |
| `--x-warn` | `#8a6100` | `#d9a83f` | amber: health warnings only, never actions |
| `--x-band` | `#edeae6` | `#24211c` | beige metric band (`Band`); never obsidian, never chartreuse |
| `--x-series-1..4` | `#33628f` `#8b5c18` `#8a4b86` `#2c6b74` | `#7fb0e8` `#d9a55a` `#d795cf` `#6cc3cf` | categorical chart ramp (steel blue / ochre / plum / teal): series identity ONLY |

Tints, not fills: status tags are `border var(--x-<tone>-line) + bg
var(--x-<tone>-wash) + text var(--x-<tone>)`. The `-line`/`-wash` tokens are
color-mixed per theme in `admin.css` (25%/5% in light, 45%/15% in dark; a 5%
wash is invisible on a dark ground) - never write a raw `/25` or `/5` alpha
on a semantic tone. No other hues. Indigo never marks status; green never
marks an action.

**Theming**: dark mode is a pure token swap - the dark palette redefines the
`--x-*` custom properties under `html[data-x-theme='dark']` in `admin.css`
and nowhere else. Never use Tailwind `dark:` utilities in either job app,
never branch a component on theme; if something looks wrong in dark, fix the
token (or add one). Three states: explicit light, explicit dark, system
default (`localStorage 'rampx-theme'`, absent = follow `prefers-color-scheme`,
including live OS changes). The attribute always holds the RESOLVED theme,
written pre-paint by the inline script from `ui/theme-init.ts` in each app's
layout and kept current by the `RailShell` toggle. `color-scheme` and the
`html:has(.rampx)` root paint follow the theme, so native controls,
scrollbars, and overscroll never show the wrong-colored ground in either
direction. Semantics survive the swap, hexes do not: dark hues are re-picked
for equivalent perceived weight (the light ones vibrate or go muddy on a
dark ground). WCAG AA is the acceptance bar, measured: every text/ground
pair >= 4.5:1 in both themes, on the worst ground each color actually sits
on (ash's is the beige band in light, 4.6:1, and the live wash in dark,
4.6:1; the old dark ash `#968f84` measured 4.0:1 there). The original light
ash `#8a8886` measured 3.2:1 and was a real AA failure; do not lighten the
muted tiers back below the bar for looks.

**Type**: Inter Tight, on a three-weight scale.

- **300 is display-only**, meaning 18px and up: the page title (26px,
  tracking `-0.02em`), a `Metric` numeral, a hero figure. Inter Tight's
  300 has genuinely thin stems, and at 11-13px on a warm grey ground
  they break up. This is not a matter of taste and it does not show up
  in a contrast check: WCAG's ratios assume a normal stroke, so a pair
  measuring 4.6-6:1 at weight 300 flatters what the eye actually gets.
  129 places set 300 on body text and it was the single biggest reason
  these apps read as hard to read. A scope rule in `admin.css` forces
  `font-light` back to 400 below 14px so the next one is harmless.
- **400 is body.**
- **500 is emphasis**, and it is load-bearing in exactly two places:
  headings (`h2`/`h3`, set in `admin.css`, so a panel title is not the
  same size, weight and colour as the body text it introduces) and the
  label register. `.font-bold`/`.font-semibold` still collapse, now to
  500 rather than 400, so a stray weight lands on the scale.

**Weight encodes ROLE, never STATE.** A heading is 500 because it is a
heading; a selected tab is not 500 because it is selected. Two reasons,
and the second is the one that is hard to argue with: bolding one item
of an otherwise even row reads as a smudge rather than as a selection,
and it changes that item's WIDTH, so the row reshuffles every time the
selection moves. State is carried by colour and by an indicator, both of
which cost no reflow. This is the ordinary typographic position (weight
is for emphasis and for rank, sparingly) and it is also why Material's
type scale gives each ROLE its own size and weight rather than toggling
weight on one size.

The earlier rule, "hierarchy comes from size and tone, never from bold",
was a good instinct against the bold-everything admin look, but taken
literally it switched off two of the four tools a reader ranks a page
with (size, weight, colour, spacing) and left the other two carrying it
on a three-step colour ramp. Measured result: 71 of the 80 section
headings in these two apps rendered identically to their own body text.
The rule is now "hierarchy comes from size, weight, tone and spacing,
and weight has exactly one step".

**The label register** is `labelType` in the kit: 11px, weight 500,
tracking `0.04em`, uppercase, ash. Column headers (`Th`), field-group
labels (`SectionLabel`), metric labels and the page eyebrow all wear it,
and nothing hand-types the string. It was 10px/400/`0.06em`, which is
three legibility costs at once (uppercase removes the ascender and
descender cues a reader uses for word shape, tracking pulls the strokes
apart, and 10px is below this document's own stated floor) and bought
about two pixels of row height.

`tnum` on everything numeric. Paragraph leading opens to 1.5 (12px) and
1.55 (14px) for `p`/`li`; table cells keep the tight default, because
table line-height is for tables.

**Shape and density**: 4px radius on buttons/tags/inputs, 6-8px on cards,
nothing larger. Rows ~40px (`h-10`/`h-11`), tight paddings (`p-4` cards,
`px-4` cells). Compact functional density beats editorial air. No box-shadows
ever; elevation is hairline borders and background-tint shifts.

**A control's boundary is not a hairline.** `--x-hair` is structure
(panel edges, row dividers); the border of a button, an input, a
checkbox or a menu trigger is `--x-rule`. An outline `Btn` or an `Input`
sitting on a `Panel` is `bg-card` on `bg-card`, so the border is the
entire thing saying a control is there, and at the hairline's 1.26:1
there wasn't one. WCAG 1.4.11 asks 3:1 of exactly this.

**Targets**: `Btn` md is 32px and sm (the row size) is 28px; both go to
36 under `@media (hover: none)`, because 28px is under WCAG 2.5.8's
floor once a finger rather than a cursor is aiming. Both used to be 28,
so `size` bought nothing. An interactive `Tag` keeps its tag-sized box
and extends its HIT area to 24px with a pseudo-element, so it can live
in a table cell and still be a control.

**Rhythm**: vertical spacing uses WHOLE 4px steps only - `1, 2, 3, 4, 6`
(4/8/12/16/24px) - never vertical half-steps (the measured drift was 71
ad-hoc margins, 22 of them half-steps, and half-steps read as mistakes
because they sit too close to the whole steps to look chosen). Within a
block, heading to body is `mt-1`; body to the next block inside a panel is
`mt-3`; between panels and sections `space-y-4`. Air is directional -
generous BETWEEN sections, tight WITHIN them; whitespace always does a
job. Horizontal inline gaps keep `1.5`/`2.5` where they do optical work
(icon beside label). The scale governs RHYTHM - margins and `space-y`
between stacked content - not component-internal padding, which is
density and is pinned by the kit (`Th`'s `py-2.5` is canonical; a
hand-written cell matching a kit component's padding in the same row is
correct, not a violation). Off-scale vertical margins need a comment
saying why; migrate old pages whenever you touch them.

**Layout standards** (the maintainer, 2026-09-05, after the same defect recurred
on Usage, AI spend and the insight tab: "use the whole page, don't do two
columns with half blank"):

- **The page fills the viewport, and one place caps it.** Never cap a
  page column or a panel (`max-w-3xl` on Usage was the model for the old
  rule and read as the page not using the page). Text wraps at its
  container's edge. The ONLY cap is `RailShell`'s content column
  (1760px, centred): a 1440p monitor is filled edge to edge, an ultrawide
  gets margins instead of 3,000px table rows, and every page behaves the
  same from ultrawide to phone because none of them decides its own
  width. Drawers are resizable from their left edge (the width is
  remembered), because a fixed column beside a wide dimmed page is the
  width nobody wants.
- **Two columns only when both carry content of comparable height.** A
  short panel beside a long one leaves half the page blank, which reads
  as a layout bug; it stacks at full width instead. A sticky sidebar
  beside a long column is fine (it never leaves a hole).
- **Headline figures are a `Band` of `Metric`s, never a panel per
  number.** A panel holding one big number and one sentence is a row
  that is 80% empty; the band puts the figures side by side and the
  derivation goes behind the caption's `Hint`.
- **Sentences in table cells wrap.** A truncated sentence with a `title`
  attribute is hover-only information; a description or a prompt is set
  as text (never mono) and clamped to two lines when it must be short,
  with the full text one click away in the row's drawer or editor.
- **Type scale**: 14px ink for the fact, 12px slate for the secondary
  clause, 11px ash for the label register, never smaller; mono is for
  identifiers (hashes, hosts, source names), never for a sentence.

**Prose**: any surface that renders running text (model rationale,
explanations, signals) uses the kit's `Prose` block - `leading-relaxed`,
8px paragraph rhythm - never bare `<p>` tags styled per page. Table
line-height is for tables. Long prose is the signal to cut copy, not to
narrow the column: one fact per block, and the derivation behind a
`Hint` (the earlier rule, "a prose-heavy surface narrows its container",
produced the capped columns above and is withdrawn). `Signal` carries
the same leading built in but deliberately NO outer margin (a primitive
with its own margin makes rhythm unfixable by the parent): stack Signals
inside a `space-y-2` container.

**Interface copy is shorter than the reasoning that produced it.** One
fact per block: a hero is the number plus the smallest sentence that makes
it actionable; the derivation, the exclusions, and the defence of the
method go smaller, into a tooltip, or nowhere (a reader who wants the
proof can hover; a reader glancing needs one fact). Never insert manual
line breaks for rhythm or emphasis - prose wraps to its measure, and
spacing between blocks separates ideas. Hedges are clauses, not sentences;
four hedged sentences per signal is the blob again. And
state-both-readings is a constraint on the CLAIM, not a mandate to show
the working: the reasoning that produced a signal belongs in code
comments and commit messages, not in the interface. Verbatim quoted data
(model rationales, user text) is NOT interface copy: render it as data
(list, attribution, its own visual form), never through Prose, so the
interface's voice and the quoted voice stay distinguishable. And
FIELD-LEVEL provenance is not a Signal: when a single value is inferred
rather than stated (a model-guessed date beside a stated one), mark it
inline - the value, then a quiet ash "inferred" in text-xs with the
basis in the tooltip - because a Signal sentence per field turns a
detail view back into the blob. Signal is for standalone claims;
inline markers are for value annotations.

**Root paint**: `html:has(.rampx)` paints the document root the theme's
canvas (short pages and rubber-band overscroll must never show the site's
own body color in either theme) and scrollbars are styled in scope (thin,
smoke on transparent, token-driven).

## Component law

**The kit has a name for every shape on these pages.** A census of both
apps found the same handful of shapes hand-built over and over, each in
several spellings: 71 panel headings in six treatments, 32 drawer
dividers in four, 27 ledger rows in seven, 23 banners in five paddings.
That drift is not cosmetic. A divider that means three different things
depending on which file you are reading, and a label register that is
11px ash here and 12px slate there, is what a reader feels as
untidiness without being able to name it. Reach for these before
writing markup:

| Shape | Primitive |
|---|---|
| page title, eyebrow, count, actions | `PageHeader` |
| a panel's heading + sentence + actions | `PanelHead` (`flush` inside `Panel flush`) |
| a section inside a drawer or detail view | `DrawerSection` |
| a ledger row, clickable or not | `Tr` (`onOpen` makes it a control) |
| an inline banner about this surface | `Notice` |
| a filter/verb bar with no search box | `ToolbarRow` (`Toolbar` has the search) |
| visible, individually removable query constraints | `ActiveFilters` |
| a control with the word that names it | `LabeledField` |
| a switch with its label as one target | `SwitchRow` |
| labelled values, two or three up | `FieldGrid` + `Field` |
| the quiet second line under a value | `SubLine` |
| a proportion, with its figure | `Meter` |
| the tracked-uppercase label | `SectionLabel` / `labelType` |
| a list read from the API, page by page | `useConnection` + `ConnectionRows` + `ConnectionFooter` |
| a long list the browser already holds | `useListWindow` + `ConnectionFooter` |
| a surface that could not load | `LoadState` (with `onRetry`) |

`Toolbar` separates search and actions from optional structured filters. Pass
the controls through `filters` and their selected constraint count through
`filterCount`; the Filters button expands them without resetting their values.
Use `ActiveFilters` below it so closing the editor never hides the active query.
Sorting and column layout stay with the actions, not inside the filter editor.

**A row that opens something is a control.** `Tr onOpen` is focusable,
Enter and Space open it, and the focus ring lands on it. Every clickable
row in both apps used to be a bare `<tr onClick>` with no tabIndex, no
role and no key handler, so every drawer was mouse-only (WCAG 2.1.1).
A new clickable row that does not go through `Tr` is a review defect.
The tracker board is an AG Grid, where a click selects the row, so it
cannot use `Tr`: its rows open from the company cell, and Enter on any
cell that does not edit opens them too. A control that opens a record is
never empty. A missing value renders a placeholder ("Unknown company"),
since an empty button is zero pixels wide and the record cannot be opened.
The row is a focusable, named `<tr>`, never `role="button"`: that role on
a row removes it from the table for a screen reader and nests every
control in the row inside a button. A `Th` with no children renders as a
`<td>`, because an empty header cell is announced as a nameless header;
a raw `<th />` spacer is the same defect.

**Overlays hold focus.** `Drawer` and `Modal` move focus in on open,
wrap Tab and Shift+Tab inside the panel, and put focus back on close.
Only the panel that owns the focused element wraps, so a Modal over a
Drawer holds its own focus and a portaled menu is left alone. A scroll
box that is not itself a control (`<pre>` with a fixed height) gets
`tabIndex={0}` so the keyboard can scroll it.

- Compose **only** from the kit (`ui/kit/`, imported as `ui/kit`).
  Missing a primitive? Add it to the kit, then use it. No bespoke
  per-page styling, no native `<select>`/controls (use `Menu`,
  `SwitchX`, `CheckRow`), no site components. One named
  exception: `StatusSelect` (the tracker's per-row status control) is a
  tag-styled native `<select>` on purpose: inside an AG Grid cell the OS
  picker beats a positioned popover on phones and stays keyboard-correct
  for free. It is the only sanctioned native control; do not add others,
  and do not "fix" it onto `Menu`.
- **A kit component that does not spread its rest props must DECLARE
  every `aria-*`/`data-*` it is given.** TypeScript does not check JSX
  attribute names that are not valid identifiers, so `<Tag
  aria-totallyfake="x">` compiles clean while `<Tag totallyfake="x">` is
  an error, on the same component. A component that destructures its
  props and does not spread a rest object therefore SWALLOWS the
  attribute: it type-checks, it builds, it renders, and the attribute is
  absent from the DOM. That shipped on `ConfirmBtn` and `Tag`, where a
  delete button carried an `aria-label` in the source, under a comment
  saying an icon-only control must carry its name, and the rendered
  button had no accessible name. Nothing failed: not the type checker,
  not the build, not a review. `ui/kit-prop-forwarding.test.ts` parses
  the kit and every call site and fails on this, because no type error
  can; declaring the prop and forwarding it is what makes a kit component
  nameable, and destructuring it without forwarding fails the same check.

- The import boundary is lint-enforced both directions (eslint
  `no-restricted-imports` in `eslint.config.mjs`): code in either job app
  cannot import `@/components/**` or site styles; nothing outside the two
  apps may import the kit. External links use the kit's `ExtLink`.
- Both apps render inside `RailShell` (nav + brand per app; the theme
  toggle lives there so both inherit it). Every nav entry names its
  `group`: the rail draws its dividers where the group changes and the
  page header reads the active entry's group as its eyebrow, so a new
  page is one entry in the nav list and no parallel route map. **A
  group must be ONE contiguous run**: the rail draws a divider wherever
  the group changes, so a group that appears twice renders as two
  sections with the same name (the tracker shipped six sections for
  five groups, with `/apply` wearing the eyebrow "Tracker" between two
  Settings entries). **One entry per subject**: pages that are views of
  one subject are the entry's `pages`, the rail shows the entry once
  and lights it on any of them, and `RailShell` renders the siblings as
  the section sub-nav (a segmented control of links above the page
  header, distinct from the underline `TabRow`), so a page never carries
  "back to"/sibling links of its own. The active entry and sub-page are
  the LONGEST matching href over every entry and page, matched on whole
  path segments, so a nested route lights one entry rather than two. The
  tracker's rail groups are Tracker (Board, Decisions, Pipeline, Stats,
  Applying), Discovery (For you, Sources & filters), Mail (one entry:
  Conversations, All mail, Unmatched) and Settings (Profile,
  Applications, Settings: Preferences, AI & keys); the admin's
  are Monitor (Dashboard, Queue, Responses, Mail), AI (AI spend: Spend,
  Models; Filters), Catalog (Postings, Sources, Companies, Locations,
  Managed boards), People (Users; Reports: Reports, List feedback),
  Settings (Config) and Diagnostics (one entry: Data flow, Posting
  inspection, Review gates, Mail consistency, Filter insight, Host
  budgets). Diagnostics holds the expert reads that explain the system
  rather than run it, the API's `Diagnostics` tag. The tracker's board additionally
  restyles AG Grid to the ledger look (theme params in `jobs-grid/columns.tsx`
  reference the `--x-*` tokens, so the board follows the theme swap;
  header/tnum/hover-action overrides in `admin.css`).
- Status hues live in the kit (`Tag` tones, `statusTone`, `taskTone`);
  `lib/format.ts` holds only value formatting.
- **Tables are `Ledger` / `LedgerHead` / `Th` / `Td`, full stop.** The
  census that prompted this found 42 hand-assembled tables with nine
  min-width treatments and the same two cell recipes copied 30 and 23
  times under different class strings. `Ledger minW={px}` owns the scroll
  container and the table; `Tr` owns the row (`dense` for `h-10`,
  `onOpen` when the row opens a record); `Td` composes
  `num`/`muted`/`mono`/`nowrap`. Raw `<table>`, `<thead>`, a bare `<tr>`
  carrying a row class string, or a hand-written cell class in new code
  is a review defect; migrate old tables whenever you touch them.
- **Every surface works at 390px.** The page never scrolls sideways
  (overflow lives in containers - already law), ledgers pan inside their
  wrappers (except a ledger whose rows carry the page's action, which
  takes `Ledger stack` so each row reads top to bottom with its buttons
  on screen), drawers and modals go full-width, grids collapse to one
  column, and inputs are 16px on small screens so iOS never zooms on
  focus (the kit's media rule handles this - do not set a smaller size on
  a page). Screenshot new layout compositions at 390px in the harness,
  not just at desktop width.

## Interaction preferences (hard-won; apply to all future UI)

- **No polling, ever.** Server events (the API's admin feed via
  `ui/live.ts`) drive debounced refetch; a manual `RefreshButton` and
  `LiveBadge` accompany them. When the feed is down, show what last loaded.
- Detail requests belong to the selected record. Both admin drawers use
  `lib/use-json-resource.ts` to abort superseded reads and ignore their
  successes and failures; changing records also resets record-specific edits.
  A failed write leaves its action available for retry and cannot display a
  successful outcome.
- Public-board first pages belong to the server navigation. The browser
  requests only later cursors through `usePublicBoardWindow`; a new server
  result retires and aborts the previous window. Failed later pages retain
  loaded rows and pause automatic loading until an explicit retry of the same
  cursor. Shared links preserve applied constraints but omit pagination.
- A source-bundle or filter-options load failure is an error, never an
  empty vocabulary. Sources reports catalog refresh failures even when it
  retains older rows; Responses offers an independent retry for each
  beside its error.
- **Nothing comes after a list that grows as it is scrolled.** The next
  page loads as the list's end nears the viewport, so anything a page
  renders after `ConnectionFooter` in the flow (an explanation, a model's
  freshness, a caveat, a refresh button, a panel) is reached only once
  every row has loaded, which for a long list is never. It goes above the
  list: in the page header's actions, a toolbar, or a status strip
  between the header and the list. What must act on the list from below
  (a bulk-selection bar and the confirmation it opens) sits in
  `ListTail` or `FooterBar`, which stick to the viewport's bottom.
  Overlays (drawers, modals, readers) may follow, since they open over
  the page. `ui/list-tail.test.ts` reads every page and fails on anything
  else after a `ConnectionFooter`.
- **Every list is a connection, read through `ui/kit/connection.tsx`.**
  The API answers `nodes`, `page_info {end_cursor, has_next_page}` and an
  optional `total_count` (job-scripts `api.connections`); a route whose
  API still pages by number or offset bridges into that shape on the
  server (`lib/connection.ts`), so the page only ever sees a connection
  and the bridge is deleted when the endpoint converts. `useConnection`
  owns the requests (first page, later pages, refresh, retry, and the
  race between a filter change and a slow reply) and asks for
  `LEDGER_STEP` nodes, never a number picked on the page.
  `ConnectionRows` closes the ledger's `<tbody>` with skeleton rows in
  the table's own columns, for the first page and for each page on its
  way, so rows land in space that was already theirs. `ConnectionFooter`
  is the one-line strip under the list: "200 of 8,503 companies", the
  next page loading as the strip nears the viewport (with "Load more"
  kept for doing it by hand), a failed page's sentence and Retry with
  every loaded row kept and auto-load paused until the retry, and "All
  8,503 companies" at the end, each announced to a screen reader. A
  list that arrived whole in one page gets no strip (its last row says it
  ended), and a surface that keeps its own sticky count passes
  `countedElsewhere` so the strip carries only the states. A
  failed or undeployed first page and an empty answer render there too
  (`LoadState`, `EmptyText`), inside the panel, so the toolbar stays
  usable. A new query keeps the old rows on screen dimmed (`Ledger
  busy={list.switching}`) until its first page answers, so the table
  never collapses to a skeleton and springs back on a keystroke. A
  server event calls `liveRefresh`, which re-reads only when nothing past
  the first page is loaded; a row the page changes is edited in place
  (`update`) rather than by reloading the list under the reader, and one
  that leaves the query goes through `remove`, which keeps `total` right.
  `rememberAs` keeps a list's rows for coming back to it, and a back
  navigation returns to the same scroll position. No pagination clicks,
  no page numbers, **and no hard caps**: a "showing 200 of 751, narrow
  the search" notice is a list that cannot be scrolled. A list
  the client already holds renders through `useListWindow` (200 rows,
  200 more as the end nears), which feeds the same footer; only a menu
  keeps its render cap, because a menu has type-to-filter.
- **Single-click editing.** Never double-click. Editing is an explicit mode:
  data reads as data (ledger tables), actions read as actions (drawer or
  panel with real-looking inputs and a prominent primary). One clear action
  hierarchy per page; one indigo primary in the header.
- **Destructive actions**: two-step inline confirm via the kit's
  `ConfirmBtn` - armed until confirmed or the user interacts anywhere else,
  deliberately NO expiry timer (a silent timeout made slow deliberation
  read as "confirm does nothing"), never `window.confirm`.
- **Drill-downs over thin pages**: a page must justify itself with
  information depth, otherwise it is a tab or an expandable row. Rich
  cross-links on dashboards and entities (quiet affordance: hover wash +
  smoke underline, arrow on metrics, never blue links), deep-linked via URL
  params (`?id=`, `?tab=`, `?status=`).
- **If it does something, it looks like it does something, and there is
  ONE way each kind looks.** The full affordance vocabulary, all in the
  kit: real buttons are `Btn` variants; inline text/counts that navigate
  or filter wear `quietLink` (dotted `--x-rule` underline at rest, solid
  ash on hover - it used to be `--x-smoke`, which measures 1.3-1.5:1 and
  is not quiet, it is absent); rows that open a drawer end in `RowChevron`; tags/chips that
  act take `Tag onClick` (renders a button wearing the dotted underline);
  value menus show their chevron (`StatusSelect`); supplementary text
  goes through `Hint` (dotted underline, tooltip + tap). Anything
  interactive wearing none of these is a review defect, and anything
  wearing one of these while doing NOTHING is the same defect mirrored.
  Quiet, never loud - but never invisible.
- **Every action group outside a row has one primary, and it wears the
  accent.** The first verb of a decision in its drawer or modal (the
  server orders choices with its recommendation first), the constructive
  verb in a bundle's section header ("All on"): `primary`, indigo. The rest of the group
  is outline; destructive verbs stay outline and turn crimson only when
  armed. Rows are the exception (see row actions below): the same verbs
  on a ledger row are all outline, because an accent on each of fifty
  rows is a wall, not a next step, and the recommended verb still comes
  first. The header's primary is still one per page.
- **A clickable row may contain separately clickable controls**: each
  control stops propagation itself (including a ConfirmBtn's ARMING
  click, which is a click too). The gesture-to-meaning map: row click
  opens the ENTITY's drawer; an aggregate row that decomposes (a group,
  a batch) expands IN PLACE with a rotating chevron. Same gesture, two
  meanings, disambiguated by what the row IS - an entity goes somewhere,
  an aggregate opens up.
- **Row actions have one anchor.** A row's own actions live in a
  right-aligned cell immediately before its `RowChevron`, as `size="sm"`
  outline buttons (`ConfirmBtn` for the destructive ones), never a primary
  and never a ghost; the row itself opens the entity, and each action
  stops its own propagation. A worklist is a ledger, not a stack of
  cards: what makes it a queue is the verbs on the row, and everything a
  row cannot show goes behind its chevron (the census that prompted this
  found the same gesture in five costumes: a ghost button, an outline
  confirm wearing a hand-typed size, cards with a primary per row, cards
  with outline verbs, and a chevron with nothing).
- **Overlays dim the screen exactly once.** Drawer and Modal share one
  backdrop treatment (30% black, no blur ever); when they stack, the
  deeper overlay adds no second dim (the kit's overlay-depth counter
  handles it) - compounding dims is what read as "background blur".
- **Every list has views, and a view is a named state of the page:
  filters, sort, search, and (where the page has one) the column
  layout.** The kit's `ViewBar` (ui/views.tsx) sits under each list's
  toolbar: the page's fixed lenses first, then the views a person saved,
  then "save as a view" whenever the current set is one nobody has
  named. The active view offers rename, "open by default" (one per page;
  it applies on load when the page opened with nothing explicit, so
  pages with deep links pass `pristine={!deepLinked}`), and forget. A
  view is nothing but the params the page already reads, in the page's
  URL names (`sort` + `dir` for the order, `q` for the search, `columns`
  as a JSON payload the bar reads only at save time via `snapshot`), so
  the page applies one through its own setters and the bar owns no
  filtering. Storage is by presence: the account's `/user/views` rows
  where the API serves them (`remoteViewStore` in `lib/saved-views.ts`
  translates params to the canonical `{filters, sorts, columns, search}`
  state and diffs saves into create/patch/delete), the browser
  otherwise (never the settings prefs), and the first empty read carries
  the browser's views up. A new list page adopts it with
  `current` + `onApply` (and `pristine` if it has deep links).
- **Tables sort.** `Th` takes `sortKey`/`sort`/`onSort`; client-side via
  `sortRows` when the whole set is loaded, the endpoint's `sort=`/`dir=`
  params when the server pages (sorting must cover the result set, not the
  loaded slice). Skip meaningless columns (actions, free text); numeric
  columns default descending. A summary that is really a matrix renders as
  a table with semantic color on the numbers, not as a wall of pills.
- **Skeletons, not shift**: every async surface loads behind a
  layout-matched `Skeleton`/`TableSkeleton`. Zero content jump.
- **Two-column** whenever the width allows (cards, settings, detail views).
- **Board status tags** (tracker): Not Applied = neutral outline; the
  active pipeline (Application Submitted through Follow-up) = indigo tint
  (in motion, worth attention); Accepted = green (the one win state);
  Rejected* = crimson; No Longer Interested = quiet muted (a decision, not
  an outcome). Mapping lives in `lib/jobs/tracker/status-tones.ts`. The
  status tag doubles as its own menu (single-click). Board rows the user
  can act on keep their one-click behaviors: never regress single-click
  editing, the status-tag menu, date autofill, or infinite scroll.
- **Charts tell the truth or they lie in your color language.** Series
  identity comes from `--x-series-1..4`, never from semantic tokens: green
  on a "Rejected" line inverts the product's own vocabulary (a failure
  series MAY use `--x-danger`, because there the claim is true). Volume
  bars are neutral smoke. Every plot carries labelled gridlines (values
  readable without hovering, tnum), the x-axis is TIME-scaled so a
  two-week gap looks like one, mixed-magnitude series get separate stacked
  plots rather than one shared axis pinning the small series flat, hover
  targets are full-height bands (never the mark itself), and a legend
  never advertises a series that is not drawn.
- **Possibilities are not facts.** Anything inferential - posting
  intelligence, model rationales, staleness guesses - renders through the
  kit's `Signal` primitive: prose with inline figures (a stat card or big
  numeral asserts; prose can carry doubt), the evidence clause on the
  signal itself ("from 168 postings we watched"), and the hedged weight
  for weak evidence so it literally weighs less on the page. Voice:
  attribute every claim to its source ("the model cited an undisclosed
  salary in 14,203 rejections" is a fact about the model; "14k jobs lack
  salary" is a claim about the world - write the first); state both
  readings of an ambiguous observation and conclude neither; an absent
  signal renders NOTHING (no dash, no "unknown" - those read as
  measurements). No semantic color: uncertainty has no polarity.
  And check the denominator before drawing a whole: model-output labels
  are often MULTI-LABEL (e.g. 21.5k rejection reasons over 14.1k
  rejections), so shares do not sum to 100 and any part-of-whole form
  (pie, stacked-100% bar, "X% of rejections") is a lie on that data -
  rank by count instead, and state the labels-per-item ratio when
  aggregating.
- **Ineligible options grey out with the reason; they do not vanish.**
  Signals disappear when the evidence is not there; CHOICES are the
  opposite case: an option the user could plausibly want (a model a task
  cannot run, an action a state forbids) stays visible, disabled, with the
  requirement that excluded it in words - because a silently missing
  option reads as a bug and sends the reader hunting. The backend pattern
  to ask for is eligible + rejection-reason on every declared option, not
  a pre-filtered list.
- **No load-bearing information behind hover.** A title attribute, a
  hover-reveal, or a hover-only chart readout is functionality that does
  not exist on a phone. Supplementary text that matters goes through the
  kit's `Hint` (tooltip on desktop, tap-to-expand everywhere); hover-only
  reveals get an `@media (hover: none)` always-visible state; chart hit
  areas take taps (tap pins the readout). Decorative hover flourishes
  (washes, underline swaps) stay hover-only.
- **The dead-posting glossary** - one vocabulary across both apps:
  **closed** = the closed-check observed the posting gone (evidence about
  the posting; may be asserted, danger tone). **unlisted** = the board's
  feed no longer lists it and nobody has checked the posting (weaker
  claim, quiet tone, never danger). **dead on arrival** = already gone at
  our first-ever check (a board-history statistic, prose only, never a
  per-job badge). Admin check verdicts (passed/rejected) are about MODEL
  DECISIONS, not posting life, and must not borrow these words. Timestamp
  columns: "When" for event logs, "Queued/Submitted/Finished" for
  lifecycle moments, "Last activity" for aggregates, "Last seen" only for
  user presence, "Updated" only for records the user edits; `fmtDateTime`
  for timestamps, `formatDate`/local-midnight for date-only strings, and
  no page-local date formatters (fmtWhen died for this).
- **Labels are for humans**: `humanize()` raw keys (`not_applied` → "Not
  applied"); timestamps compact via `fmtDateTime` ("Aug 24, 10:02 PM");
  money reads as money (`fmtCost`); date-only strings format as local dates.
  Short data histories get an honest note ("usage data starts …"), not a
  broken-looking chart.

## The principles these rules come from

The rules above are the local, checkable form of four bodies of work.
When a rule does not cover your case, reason from these, and write down
what you concluded.

- **Nielsen's ten usability heuristics.** The ones this kit keeps
  failing and re-fixing: *visibility of system status* (`LiveBadge`,
  `Skeleton`, `Notice`, and the standing ban on a spinner that hides
  what last loaded), *match with the real world* (`humanize()`, the
  dead-posting glossary, money that reads as money), *user control*
  (`ConfirmBtn`'s two steps and no timer; a failed write keeps its
  retry), *consistency* (the table above), *recognition over recall*
  (ineligible options grey out with the reason rather than vanishing),
  and *help users recognise and recover* (`LoadState` says whether we
  are broken or merely waiting on a deploy, and never lets either read
  as an empty result).
- **Visual hierarchy** is built from size, weight, colour, spacing and
  position, and a system that forfeits any of them makes the rest carry
  more than they can. This kit forfeited weight for a year; see the
  Type section.
- **Gestalt.** *Proximity* does the grouping, not rules and boxes: a
  `Field`'s label sits nearer its value than the next `Field`, a
  `Band`'s metric lines sit nearer each other (`gap-y-5`) than the
  metric beside them (`gap-x-8`), and air is generous BETWEEN sections
  and tight WITHIN them. *Common region* is what `Panel`, `Band` and
  `DrawerSection` are for; reach for a region before reaching for a
  divider. *Similarity* is the affordance vocabulary: one look per kind
  of thing, which is why a second spelling of a shape is a defect even
  when it renders acceptably.
- **Laws of UX**, the ones with teeth here: *Fitts* (target sizes above,
  and row actions anchored in one place so the cursor learns where to
  go), *Hick* (one primary per action group, and rail entries grouped
  into contiguous sections so a sixteen-item nav reads as five choices),
  *Jakob* (a menu trigger looks like a select, a switch looks like a
  switch, a tab looks like a tab), *Von Restorff* (exactly one indigo
  thing per group, which is what makes fifty decisions in a row quick),
  and *Doherty* (skeletons and optimistic affordances, never a blank
  page while something loads).

## Process

- **One worktree per session.** Several sessions run against this
  repository at once, so one session's branch switch lands in every other
  session's working tree, silently and with no error anywhere. That has
  produced six incidents in a single evening across four sessions: a
  session verifying a fix against a tree that no longer contained it, a
  stale read of another repository's checkout that nearly shipped a wrong
  report, uncommitted work sitting in a tree another session was about to
  move, and a session switched onto someone else's branch mid-task. None
  of these fail loudly; each one produces a confident wrong answer. Take
  your own tree before you start:

  ```
  git worktree add ../portfolio-<task> -b <branch> origin/main
  ```

  Reading a file out of another session's checkout is the same failure in
  a quieter form: a stale file parses, contradicts nothing, and looks
  correct. Read across checkouts by revision, never by path
  (`git fetch origin && git show origin/main:app/…`), and check
  `git log origin/main` first, because a local tree can sit behind or
  ahead of it.

  **In a tree you do not own, stage by path.** Never `git add -A` or
  `git commit -a`: the diff you are looking at is not the only one in the
  tree. Another session's uncommitted work has already been saved once by
  this rule alone. Sibling repositories carry the same rule
  (`docs/agents/working-agreement.md` in job-scripts).
- Work directly on main; the gate (tsc, eslint, tests, build) is the
  safety net and must be green before every push.
- Verify by code review and functional checks. Screenshot only when a
  change is genuinely visual-risk (new layout compositions, theme/token
  changes) - not as a ritual.
- **The screenshot harness is a pattern any session can use** (the gated
  apps cannot be loaded directly, so components render outside the gate
  with fixtures): write a throwaway page at
  `app/(site)/dev-preview-<session>/page.tsx` (session-suffixed - two
  sessions sharing one route path collide in this shared tree) with an
  `/* eslint-disable no-restricted-imports */` header, import the real
  components with hand-made fixture props. For whole pages (which fetch),
  stub `window.fetch` in a useEffect on the harness page: bind the real
  fetch, intercept only your surface's `/api` prefix, and switch on a
  query param per state - a never-resolving promise for loading, a 500
  Response for error, JSON fixtures for full. That drives each page's
  real code paths through all four states, which the deleted mock layer
  never could (there is NO mock and none may be reintroduced: fixtures
  encode the author's belief about the server and cannot falsify it -
  one night of mock-backed verification produced five missed defects and
  three invented ones; verify shapes against the backend router source
  instead). Run `yarn dev` on a session-unique port, screenshot via
  headless Playwright at desktop and 390px - and 390 MUST come from
  Playwright's `viewport` option (which drives CDP
  `Emulation.setDeviceMetricsOverride` and gives a REAL 390 layout) or
  from that CDP call directly - never from Chrome's `--window-size`,
  which silently clamps the headless viewport to a ~500px floor and then
  CROPS the capture to 390: the probe reads `vw=500`, the PNG is 390
  wide, and the result looks exactly like a text-wrapping bug while
  being entirely fictional (two sessions independently lost time to
  this; one chased three phantom fixes). No-dependency CDP variant:
  launch `chrome --headless --disable-gpu --remote-debugging-port=<port>
  "--remote-allow-origins=*" about:blank` (the asterisk MUST be quoted
  or zsh globs it and Chrome never starts), then over the WebSocket
  (Node 24 has one global) send setDeviceMetricsOverride
  {width:390, mobile:true}, Page.navigate, Page.captureScreenshot.
  Probe from inside the page before capturing (see the next bullet),
  because this failure mode is silent - then DELETE the page and
  `rm -rf .next/types .next-*/types` (dev writes route validators into
  the shared `.next` regardless of NEXT_DIST_DIR, and a stale validator
  fails every session's tsc). Fixtures verify LAYOUT, not production
  data: a surface screenshotted from fixtures is "layout verified",
  never just "verified". Major redesigns still run a review loop with
  the backend session before the maintainer sees them.
- **The capture driver lies in two directions, so assert from inside the
  page before every capture.** `setDeviceMetricsOverride` does not always
  take: a probe read `innerWidth` 405 while the capture clipped to 390,
  which presents as a CSS wrapping bug and is fiction. The theme reverts
  just as quietly: a run set dark, reported success, and produced light
  PNGs. Both failures produce a plausible image, so nothing in the
  artefact shows the defect, and one assertion at the start of a run does
  not cover a later capture. Before each shot, in one probe evaluated in
  the page: re-assert the metrics override and re-read `innerWidth` until
  the page agrees on the width you asked for, re-assert the theme and
  read back a RESOLVED token (`getComputedStyle` on `--x-canvas`, not the
  class you just set), and check `scrollWidth <= innerWidth`. A capture
  whose probe did not agree is not evidence; retry it or say it was not
  captured.
- When screenshotting, check both themes, and check scroll boundaries,
  scrollbars, and native controls at the edges (the bleed class runs in
  both directions now).
- Verify interactive flows at automation pacing too (slow, seconds between
  clicks, occluded window): it exposed two shipped bugs that human-speed
  clicking never would. The failure class is time-dependent UI state -
  rAF-driven animation (freezes when Chrome throttles occluded windows;
  keep resting states on screen, CSS-animate as decoration) and hidden
  expiry timers (silently reset state mid-interaction; disarm on outside
  interaction instead).
