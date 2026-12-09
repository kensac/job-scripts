# Extension runtime

Read this before changing `extension/runtime/application.js` or its modules.

`application.js` owns the session, adapter reader, panel event routing, operation
lease, and manual edit guard. Keep browser messages and the reader contract at
this boundary. The modules under `extension/runtime/` each own one part of the
application flow:

- `preferences.js` loads browser and account preferences and saves changes.
- `application-context.js` reads the person's profile, saved answers, and
  drafts. A request from an earlier page must not repaint the current page.
- `page-fill.js` runs one page of autofill and the decision to advance.
- `answer-review.js` owns saved answer review and draft edits.
- `report-capture.js` records the form state; `report-panel.js` handles the
  person's report note.
- `submission-tracker.js` arms, watches, confirms, and records the person's
  submission attempt. It derives final values from the form at arming time.
- `panel-shell.js` renders the shared panel frame and operation controls.

Pass changing fill and panel state to a module through accessors, so a later
page or review action sees the current record. Build the modules before
starting the submission watcher or offering the Autofill button. The extension
never presses the employer's Submit control. The person's click or form submit
arms tracking, and a confirmation signal or explicit confirmation records it.
The page under one URL changes only when none of the filled controls remain on
screen. A control appearing or leaving beside them is the same page and keeps
the fill, so the submission records against it.

The popup and the keyboard commands reach a tab's flow only through the
background worker, which sends `{kind: "tab", action}` (`status`, `autofill`,
`show`) to the tab. Only a frame with a reader listens, so the frame holding
the form answers; no answer means a page the extension does not fill. The
flow starts Autofill only from a mounted, idle form with no tracked
submission, and reports whether it started. The apply queue lives in
`background/queue.js`; the popup holds no queue or session of its own.

Verify a runtime split with extension typecheck, build, unit tests, and the
browser tests (`npm run test:e2e` in `extension`; CI does not run them, and
`PREVIEW_PORT` moves the preview server off 8769 when another checkout holds
it). The browser suite exercises the popup, startup, form filling, review,
manual edits, and submission tracking, which static checks do not establish.

## A worker from another build

Chrome can keep running the service worker an older build registered after
the extension's files change: a browser restart reads new content scripts
from disk and leaves the registered worker alone until the extension is
reloaded. Every bundle of a build carries one `BUILD` id
(`runtime/worker-build.ts`, defined in `wxt.config.ts`), and the worker
answers `{kind: "build"}` with it. A reader at startup, and the detector when
its injection is refused, compare; on a mismatch they load
`worker-check.html` in a hidden frame, which reloads the extension at most
once per build, and the new worker puts the detector back in the page that
asked. The worker answers a message it does not route with an error, never
as an API call: only `{path}` without a `kind` reaches the instance. Cover a
change here with `tests/worker-build.test.ts`.

## The instance connection

No build names a site. Every request to the Job Tracker is built in
`background/api.js`, in the background worker, with a connection from
`background/instance.js` (URL, access token, the instance's extra headers),
never from a content script and never with a hard-coded origin. Keep it the
one module that does so: a generated API client or a version check against
the instance replaces it in one change. Work recorded against one
instance carries its connection: a page report is addressed when the queue
first sees it, a submission when it is armed, so pairing with another
instance mid-flight never sends it there. A setup page can only ask; the
pairing is stored from the extension's own page after the person confirms
the host (`background/connection.js`). Cover a change here with
`tests/connection.test.ts` and `tests/instance-bridge.test.ts`.

## Places and the person's view

A place search (Greenhouse's, Lever's and Ashby's location box, a table
picker for the location or city fact) takes its result through
`adapters/places.ts`: the result named for the place typed whose state,
province or country is the person's, never the first the geocoder listed.
A reader that names the location fact for its location control gets the
profile's place, not an answer banked from an earlier form. The submit
compares each final value with what the fill showed, so the fill's own pick
is never banked as the person's.

A reader focuses a control with `preventScroll`: the fill does not move the
page to a control it only types into. A label's click focuses its radio, so
a reader that clicks a label focuses the radio first, without scrolling. A widget that scrolls itself when it
opens (react-select's menu, a table picker brought under the pointer) still
does. The panel's corner is checked when it paints or changes size and chosen
afresh when the window does, never on a scroll, and it leaves a corner only
for one that covers fewer of the page's actions. It tucks off a field the
person moved focus to, not one the fill focused.

## Page reports

Keep all captured non-script markup without a length cap. The background worker saves a report in
local storage before sending it. It retries pending reports after a failed
request or worker restart. Split each report into bounded requests, and reuse
the same upload id and chunk indexes on retries. The API marks a report
complete only after every chunk is stored. A completed report keeps its chunks
as the page's durable copy; list and detail reads must not assemble the whole
page in the API process. Remove the local copy only after completion succeeds.

## Published tables

A form table can be published (`tools/publish_tables.py`), and the bundled
copy is the fallback. Fetch the manifest from `/v1/extension/table`
(`schema_version=1&system=<id>`), then each chunk for its named revision.
Reject a missing or changed chunk. Accept only the `chunk-chain-sha256`
`digest_algorithm`: it chains the SHA-256 of each chunk with its index and
length. Start with 32 zero bytes. For each chunk, hash the domain
`form-table-chunk-v1\0`, the previous digest, its 8-byte big-endian index,
its 8-byte big-endian length, and its SHA-256 digest. Verify before parsing
the table or saving it in local storage, then run `tableProblems` on it: a
table this build's reader cannot run, a newer format's included, is no
table. A failed refresh may reuse only an unexpired verified copy.
Otherwise use the bundled table. The chunk route serves any revision ever
published, so a refresh can finish while an administrator publishes another.

The format has one definition, `adapters/table-format.js`. The publisher runs
it through `scripts/table-problems.mjs` before writing; the API checks only
that a table is published under its own `system`. The retired
`/v1/extension/recipe` answers 404 until its sunset, which older extensions
read as "use the bundled table".
