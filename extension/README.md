# Job Tracker Apply

A Chrome extension that fills an application form from your Job Tracker
profile, drafts and remembered answers. You check the form and click its
submit button; the extension never does.

## Load it

1. Download `job-tracker-apply.zip` from your Job Tracker's **Set up the
   extension** page (`<your Job Tracker>/extension`), or from a release of
   this repository, and unzip it. To build it yourself instead, run
   `npm ci` and `npm run build` in this directory with Node 24; the build is
   `extension/.output/chrome-mv3`.
2. At `chrome://extensions`, turn on Developer mode, choose Load unpacked,
   and pick the unzipped folder (or `.output/chrome-mv3`). Load the built
   folder, not this source directory. To update, replace the folder's
   contents, click Reload on the extension's entry, then reload open
   application pages.
3. Fill in your profile on your Job Tracker (Applications page): the facts
   every form asks, plus your experience and education, and choose a
   default resume. A resume must be uploaded as a PDF for the extension to
   attach it; a pasted one has no file.

## Connect it

One build works with any Job Tracker. It connects by pairing: your Job
Tracker gives the extension a personal access token named for this browser,
and every request the extension makes carries that token
(`Authorization: Bearer`) and never your browser's cookies. You can see and
revoke the token on your Job Tracker. The extension never asks for your
password.

- **From the setup page.** Signed in to your Job Tracker, open its Set up
  the extension page. It shows whether the extension is installed, paired
  with this Job Tracker, and accepted by it. Choose Pair: the page creates a
  token for this browser and hands it to the extension, which opens its own
  window asking you to confirm the address. Nothing is stored until you
  choose Pair there; Cancel, or closing the window, tells the page to revoke
  the token.
- **By hand.** Open the extension's popup and choose Connect to Job Tracker
  (or Change, once connected), or its Options at `chrome://extensions`.
  Enter your Job Tracker's address and paste a token created on its Set up
  the extension page.

Either way Chrome asks you to let the extension reach that host, unless it
already can: every https host is already granted, because the extension
reads forms on any employer's site, and so are `localhost` and `127.0.0.1`. A
plain-http Job Tracker elsewhere on your network is asked for when you pair,
and the page warns that the token crosses the network unencrypted.

A Job Tracker behind an authenticating proxy (Cloudflare Access, an SSO
gateway) needs headers on every request. Add them under Headers this
instance needs when pairing, such as `CF-Access-Client-Id` and
`CF-Access-Client-Secret` for a Cloudflare Access service token. The
extension sets `Authorization` itself, and the browser owns `Cookie`, `Host`
and `Origin`, so those cannot be added.

When your Job Tracker refuses the token (you revoked it, or it expired), the
panel and the popup say so and link the Set up the extension page to pair
again; nothing fails silently. Disconnect, on the Options page, forgets the
token in this browser; revoke it on your Job Tracker too.

**Either address works.** Your Job Tracker's address can be the web app's
(where you sign in) or the API's own, such as a Compose setup with no web
service or the API on its own port. The API serves every route under `/v1`,
and the web app forwards `/api/<path>` to the API's `/<path>`, so under the
web app's address the API is at `/api/v1/` and under the API's own it is at
`/v1/`. Pairing asks `/api/v1/user/settings` first and, if nothing is there
(a 404), `/v1/user/settings`, and keeps whichever answered for every later
request, the public feature switches and form tables
(`<root>/extension/config`, `<root>/extension/table`) included. A pairing
made before the extension recorded this uses `/api/v1/`. The setup page is
`/extension` under the web app's address; an API addressed directly has
none, so pair it by hand.

**A build made for one Job Tracker.** `JT_INSTANCE_URL=<address> npm run
build` presets an address. Until you pair, such a build uses that address
the way builds did before pairing existed: it rides your session cookie on
that site, so you sign in there in the Chrome profile you apply from, and an
ended session says Sign in. Pairing replaces it, and the token is used from
then on; Disconnect returns the build to its preset. A build without
`JT_INSTANCE_URL` talks to nothing until it is paired.

### The setup page's side

The setup page belongs to the web app. It names its Job Tracker in
`<meta name="job-tracker-instance" content="<address>">` (same origin as the
page) and talks to the extension with `window.postMessage` on its own
origin. The extension's half is `runtime/instance-bridge.ts`, which lists
the messages; the decision to pair is `background/connection.js`.

Each build names itself: `chrome://extensions`, the panel's footer and every
report show the version, the commit it was built from and the day, such as
`0.5.0 · 08473d25 · built 2026-11-29`. If yours names an older commit than
main, rebuild and Reload. A builder that copies the tree without `.git` can set
`JT_BUILD_ID` to the commit instead.

## Use it

The answer-review panel lets you search the form, show only unanswered fields,
find a control on the page, or edit and refill one answer. Save draft & suggestions
keeps your feedback with that application. Generate new draft uses that feedback
and your configured model, but leaves the employer's form unchanged until you
choose Apply this answer. Copy and answer history are available in each editor.
Files, dates, manual-only controls and repeated sections stay on the form.

Autofill keeps existing answers. Clicking into a text field, typing, or
changing a control during an active fill stops automation; Fill remaining
blanks will not overwrite that field.
Explicitly applying or refilling one field is the way to replace its value.
Theme changes, minimising and search keep an unsaved editor open in memory.
Reload saved answers discards unsaved editor changes and reads the server copy.
Saved drafts and feedback survive page reloads when the URL and field identities
match an open fill. Submitted fills remain immutable.

Pause holds the operation at its next adapter checkpoint, including inside
dropdown waits. Resume continues that operation. Stop cancels further writes;
it does not undo answers already filled or cancel billing for a request already
sent. Only one operation can own the form at a time. Navigating away stops it.

Open a posting's application page on a supported ATS; the panel in the
corner appears when the form does, with or without a reload, and can be
minimised to a pill. Click Autofill: it fills what your profile, your
remembered answers and your drafts cover, then asks the model once about
whatever is still blank and fills that too, marked "ai". Consents and acknowledgements, files and date
pickers are always yours. Check everything, and click the form's own
Submit button: what you typed or picked, and every model answer you left
in place, is remembered for the next form with the same question
(free-text answers are not), and the posting is marked submitted on your
board.

A profile value may list alternatives in order of preference, such as
"South Asian | Asian" for ethnicity: a choice field takes the first
alternative the form offers, a text box takes the first alternative.

"Report an issue" sends the page as the extension saw it, with a note,
for triage: use it whenever a field was read wrong, filled wrong, or not
filled at all.

## Before you submit

After a fill, the review opens on a checklist of what still stands between
the page and its Submit button, grouped by what you do about it: required
blanks, files to attach, AI answers to read, saves the form did not confirm,
and optional blanks, under a bar of how many fields are answered. Each entry
jumps to its control. An AI answer stays listed until you change it or mark
it Looks right, which saves the approval with the application (in the
answer's history, with the value and the model) so it holds across reloads
and the drafter can be measured against what you approved. Everything that
filled is one line ("34 filled") under the checklist and opens on request
with search, the answer cards and Reload saved answers. Pause and Stop ride in
the panel's header, so they stay in view when it is scrolled or minimised.
Minimised is remembered for the tab, and Escape minimises outside a text box.

## The toolbar popup and the apply queue

Click the toolbar icon (Alt+Shift+J) for two things. **This page** says what
the current tab is: a form Job Tracker fills (with Autofill this page and Show
the panel), a posting on a site it fills, a filled or submitted application,
or a site it does not fill. **Apply queue** lists the postings on your board
you have not applied to, newest first: open, not hidden, no status or
application day, no submitted fill, and on a system this build has a reader
for. Each row shows the company, the system, where, the pay when the board
knows it, and how long it has been up. Click a row to open it in this tab;
Ctrl or Cmd-click opens it in a background tab. Hide hides the posting on
your board.

Open the next job (Alt+Shift+N, from anywhere) opens the newest posting you
have not opened this browser session, so a posting you looked at and left is
not offered again until the session ends or you start the queue over. After a
recorded submission the panel offers the same button, so the loop is open,
Autofill (Alt+Shift+F), check, Submit, next. Shortcuts are rebound at
`chrome://extensions/shortcuts`.

The queue is `GET /user/apply/queue`, a connection (`first`, `after`) the
popup reads one popup-height of rows at a time. The extension sends the names
of its own readers as `ats`; the server keeps the ones a board row can carry.
A signed-out read says to sign in, a failed one says so with Try again, and
neither is shown as an empty queue.

## Submission tracking

The panel separates an attempted submission, a confirmed application, and a
submission saved to your board. It watches the supported form's Submit
button and native form submission, including when you did not use Autofill.
An attempt survives redirects within the same tab, frame and origin while
the browser session stays open. The extension must run on the destination
page to observe its confirmation.

A confirmed submission that could not be saved offers Retry saving. That
retries the Job Tracker receipt, never the employer's Submit button. If no
confirmation appears, I submitted this application lets you confirm the
outcome yourself. A saved submission without a matching catalog job says
that no board status changed. Nothing infers success from a button click
alone.

Autofill preferences holds the free-text drafting and automatic page
advance switches. Filled items shows answer previews and their sources;
repeated sections still need review on the form. Theme and minimise controls
stay in the header.

## Server switches

Before each Autofill the extension asks your Job Tracker's public configuration
route for this job site's adapter and pins the answer for that fill: four
switches (autofill, AI suggestions, resume upload, automatic page advance)
and whether the adapter is disabled. The response is data only, validated to
the byte, and cached in the browser for the lifetime the server names; a
cached disablement is never replaced by enabled defaults because a refresh
failed. With nothing valid to hand, Autofill pauses and offers Try again,
while reporting, manual Submit and submission tracking keep working. Page
advance needs the server's switch and your own. Selectors, event dispatch
and navigation never arrive through the switches; a new form operation is a
release.

The one exception, chosen for developer-mode and self-hosted installs, is the
form table a reader runs from (the `adapters/tables/` files). Before each
Autofill the extension also asks the public table route for this system's
published table; if one comes back, decodes to the digest the server named,
and passes the same format check the build runs on the bundled tables, that
table is pinned for the fill, otherwise the bundled table is used. A publish
(`tools/publish_tables.py`) fixes a site whose form changed without a new
package; rollback is a publish of the earlier table. The table arrives as
base64 chunks of plain JSON; nothing about it is hidden. The Chrome Web
Store's policy treats such a table as remote logic, so an install from the
store would run with this route switched off. A converted recipe
(`adapters/recipes/`) is always the one bundled with the build.

## What the panel says before it fills

The panel opens on state, not on an invitation. Its heading is the posting
when the url matches one on the board and the page's own title when it does
not, and it says which of the two is true. Under the Autofill button are the
three sources a fill draws from, each with how much of it there is and each
opening on what it holds: the profile facts that are set, the answer bank
with how often each answer has been used, and the drafts written for this
posting. They used to be three words in a row that did nothing.

A matched posting also shows its pay, where it is and when it was posted
under the heading, and a warning when the board's closed check found it
closed. An ended session is said there too, with a sign-in link, before
Autofill is chosen rather than after it fails.

One read answers all of it: `GET /user/apply/context?url=`, which matches the
url to a posting and returns the profile, the bank and that posting's drafts.
It opens no fill and writes nothing, which is what makes it safe to call the
moment the panel appears; `/user/apply/resolve` is the one that opens a fill.
The answer is kept for the page rather than re-read on every repaint, and a
late answer never paints over a fill the person has already started.

## Moving the panel

Drag the panel by the grip (⠿) or the brand beside it, minimised or not; with
the grip focused, arrow keys move it and Shift moves it farther, and a screen
reader hears where it went. Near an edge a dashed outline shows where it will
snap, and it snaps there on release. It never leaves the window and is
clamped again when the window resizes or zooms. Where you put it is kept per
site across reloads and for the tab; Reset panel position (footer) returns it
to the automatic corner, which avoids covering the page's Apply button. When
a focused field (or one Find on page goes to) is under the panel, the panel
tucks to the edge with an accent strip and a chevron showing, and comes back
on hover or focus; without motion when reduced motion is set.

## Where the panel sits

The panel is in a shadow root, and its host is a manual popover, so the
browser puts it in the top layer. `position: fixed` alone is not enough: a
transform, filter, backdrop-filter, contain or perspective anywhere above it
makes that ancestor the containing block, and the panel then scrolls away
with the form. Nothing dismisses a manual popover, and nothing on the page
can paint over the top layer. The host itself is a box of no size, so the
viewport outside the panel stays the page's to click.

That covers a form the window holds directly. An employer's careers page
embeds the application instead (Greenhouse's embed is one: 6084px tall inside
an 805px window on `app.careerpuck.com`), and `position: fixed` inside an
iframe pins to that FRAME's viewport, so a panel mounted beside the form
rides the page down and out of sight. The top layer does not help, being
per-document.

So the two split by frame. `runtime/application.js` stays with the form, because the flow
cannot leave the form's document: the reader hands back DOM nodes, `capture()`
walks the markup around each field, and the fill types into the controls.
`ui/panel.js` shows the panel, in the top frame when the form is embedded, and
the background worker relays each operation there and each event back, since
two content scripts in one tab cannot speak to each other. Everything the
frames send is one way: the flow paints by id and every event carries the
panel's input values with it, so nothing is ever read back across a frame.

This is what `scripting` and the `https://*/*` host permission are for: the
worker puts `panel.js` in the top frame of whatever page did the embedding,
which is not a host the extension can name in advance. The same permission
lets the worker put a detected reader's content script in an employer's
page (see Supported). Greenhouse's form API under `host_permissions` is
subsumed by that pattern and stays because it records an endpoint the worker
calls. `localhost` and `127.0.0.1` are for a Job Tracker run on your own
machine, and `optional_host_permissions` (`http://*/*`) for one served over
plain http elsewhere, granted only when you pair with it (see Connect it).

`web_accessible_resources` publishes `panel.css` to the shadow root. Every
match pattern there must have the path `/*` exactly, whatever the content
script matches: Chrome refuses to load the extension otherwise, with
"Invalid value for 'web_accessible_resources[0]'. Invalid match pattern."

## Local panel preview

Run `npm run preview:build` in `extension`, then run
`python -m http.server 8768` at the repository root and open
`http://localhost:8768/tests/extension/panel-preview.html?reset=1`.
The fixture uses fictional values and replaces every extension API call.
`state=error`, `state=empty`, and `state=loading` exercise resolve states,
and `policy=off` the paused panel a failed configuration read leaves.
Submitting the demo navigates to a confirmation page with a failed save;
remove `fail=1` from that URL to exercise recovery. No real application is
submitted. Run `npm run typecheck`, `npm run build`, and `npm test` in
`extension` for regressions. CI produces an installable zip as its extension
artifact. An unpacked extension needs reloading after rebuilding; a backend
deployment does not update it.

## Supported

- Ashby (`jobs.ashbyhq.com/<org>/<id>/application`): text, email, phone,
  url, number, textarea, file, yes/no buttons, choice questions (radio
  groups and searchable dropdowns), the location search box, and the
  education history widget. Review repeated sections on the form.
- Greenhouse (`job-boards.greenhouse.io`, `boards.greenhouse.io`, the
  `.eu` hosts, and the form an employer embeds on its own careers site,
  which is the same page in an iframe): the fields come from Greenhouse's
  public form API, fetched by the background worker, and are paired with
  the page by id; text, phone, file, checkbox lists, and the react-select
  dropdowns, which open only in a visible tab.
- Lever (`jobs.lever.co/<company>/<id>/apply`): text, select, radio and
  checkbox cards, textareas, file.
- Workable (`apply.workable.com/<company>/j/<id>/apply/`): text, phone,
  file, radio and checkbox questions, the lists that open on click, and the
  education and experience editors, one profile row per entry. Open the
  Application tab first: its link moves to another page, which would end a
  fill.
- SmartRecruiters (`jobs.smartrecruiters.com/oneclick-ui/company/<company>/publication/<id>`):
  the personal details, city and phone country pickers, resume, the
  experience and education editors, and the screening page's lists, yes or
  no choices, numbers, text and consents, all inside web components' shadow
  roots. On the posting page the panel offers the link to the form.
- Dayforce (`jobs.dayforcehcm.com/<locale>/<company>/<portal>/jobs/<id>/apply/...`,
  applying without an account): the resume, which Dayforce reads into the
  form (the fill waits for it, keeps what it read and fills the rest), the
  personal details, the country, state, dialing code and source lists, the
  other personal questions (the preferred contact method, the source's
  details), the education and employment records, one profile row per
  record, and the questionnaire's choices, lists and text. A record Dayforce opened from the resume that it
  will not save (it may ask why a role ended) is left open for you. On the
  posting page the panel offers the Apply button.
- JazzHR (`<company>.applytojob.com/apply/<id>/<title>`, and the same form
  on an employer's own careers host, found by its form's marks): the
  personal details and address, the resume, the standard questions the
  profile answers (salary, start date, relocation), the employer's
  questions (lists, text and checkbox answers), and the self-identification
  lists, veteran and disability choices with the disability form's name and
  date. The table's `blank` names JazzHR's "No answer" options: a list
  still on one counts as unanswered, they are never offered as answers,
  and "Decline to answer" is picked only when the fill declines.
- BambooHR (`<company>.bamboohr.com/careers/<id>`): the form opens on the
  posting page from its Apply button. The personal details and address,
  the province and country lists, the resume (the page swaps its input for
  the file's name), pay, website, LinkedIn, school, the self-identification
  lists and veteran choice, and the employer's yes or no, choice, text and
  long-text questions. Its lists open from the keyboard only, so a list
  that does not open on a click is opened with Enter.

Forms embedded on an employer's own careers page in an iframe work
too (Greenhouse's embed is one). An ATS that serves its careers site from
the employer's own domain (Avature on jobs.siemens.com, Eightfold on
jobs.northropgrumman.com, JazzHR on careers.<employer>.com) is found by
the page instead of the host: `runtime/detect.ts` runs on every page no
reader's pattern covers, looks for the marks a form table lists in `marks`
(or a recipe in `embeddedPaths`), and on a match the background worker puts
that reader's content script in the frame. It sends nothing unless a page
carries a mark. An ATS whose reader lists no marks is still reached only on
the hosts it names.

The systems above Workable have readers written in code. Workable and every
system added after it is a form table under `adapters/tables/`, read by
`adapters/table.js`. A table is written from the system's live public form
and names only where the reader runs and which control takes which profile
fact; how a control takes its value (typed, chosen, checked, uploaded,
picked from a list) the reader works out from the control. The format is
described in `adapters/table-format.js`, which also checks it: the build
refuses a table with a problem. Every table's pull request says which public
postings it was written from and verified on.

The systems whose forms sit behind a sign-in (Oracle Cloud, Amazon, Google,
Meta, iCIMS, Apple, LinkedIn, Indeed, SEEK, TikTok, ByteDance, Taleo,
SuccessFactors, Avature, BrassRing, TalNet, GovernmentJobs and UKG Pro)
cannot be read without an account, so their tables are a
one-time baseline from the earlier extension tables, carried over by
selector. They hold what the format can say: a control a form names only by
its words is found with `:has-text("…")`, and a fact answered by one of
several radios names them as `choices`. Flows the format has no word for
(sections to expand or save, a step after a fill) did not carry over. A fix
to one of these tables comes from its live form, as for any other.

Every other ATS under `adapters/recipes/` (Jobvite,
Rippling and the rest) is filled by `adapters/recipe.js` from
converted tables that form tables are replacing: fields that know their
fact, custom questions found by selector, and forms that span pages, advanced page by page up to the one
that submits. Education and experience sections are filled from the rows on your
profile, one entry at a time. Consents are filled: the extension relays
your consent.
Workday and the other enterprise systems need you signed in first; the
panel appears once the form does.

Each adapter is an imported factory under `adapters/`. A reader exposes `ready`,
`read` (fields with key, label, kind, required, options), `fill`,
`current`, `submitButton` and `submitted` (the ATS's own confirmation
screen, which is what marks the posting submitted). The public contract is
`adapters/types.ts`. Profile data and operation control are passed into the
factory, never installed on `window`. Shared native-value writes live in
`adapters/dom.ts`; widget-specific selectors stay with their adapter.

`scripts/entrypoints.mjs` derives one WXT content entry from each form table,
each recipe and the handwritten host registry. The build includes only that host's table in
its content bundle. The generated entries, manifest and output are not source
files and are not edited or committed. `tools/convert_ats_config.py` produces
the recipe JSON; `tools/publish_tables.py` publishes the form tables. There is no
second global-script adapter runtime or manually maintained manifest.
