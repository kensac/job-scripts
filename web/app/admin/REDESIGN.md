# The product redesign: screens, not serializations

Status: PROPOSAL (the maintainer asked for a plan, not patches). Owners noted per
screen. The law-sized pieces land in DESIGN.md when a screen ships; this
file is the plan and dies when the last screen does.

## The fault, named

We have been rendering data structures. Every field the API returns got a
line; every line got the same weight, size, and rhythm; so every surface
converged on the same wall. The epistemics are right - the caveats, the
attribution, the hedges - but they are SERIALIZED, and a serialization
with a stylesheet is still a serialization. The maintainer's "the product design
is horrible" and the Ramp-vs-Stripe instinct are the same observation:
Ramp's airiness works when there are few things and each is a statement;
we have many things, most of them qualifiers. Stripe's density is not
tightness - it is HIERARCHY: small quiet labels, one prominent value,
tight inside a unit, generous between units. We built the inverse.

## The model: three voices, one subject

Every screen is composed of UNITS, and every unit contains at most three
voices, each with exactly one visual register:

1. **The subject** - the thing the person came to see. An email's BODY.
   An application's COMPANY + ROLE. An evidence unit's QUOTE. One per
   unit, visually dominant (size or ink, not bold), never truncated when
   whole (per #247's is_whole_message).
2. **Record facts** - provenance and properties: sender, date, source,
   confidence, counts. They render as LABEL-VALUE CLUSTERS (SectionLabel
   over a compact grid or a single metadata line), never as prose
   sentences, and never interleaved with anything else. A fact does not
   get a sentence; it gets a label.
3. **The system's voice** - what WE did, read, or believe (prefilter
   commentary, classifier readings, hedges). Signal register, visually
   set apart from the record (the existing left rule is right), and
   COLLAPSED BY DEFAULT to one line when it exceeds one thought
   ("Read as interview - Acme - 0.92 · details"). The system never
   speaks inside the record's cluster.

The unit rule that makes hierarchy automatic: **one prominent element per
unit; everything else is a label-value pair or a collapsed system line.**
Two adjacent elements at the same weight means one of them is wrong,
unless they are siblings in a list.

## Screen plans

### Mail reader (owner: 58)
- The drawer chrome owns the title; the body NEVER repeats the subject as
  an H1. Under the chrome: one metadata line (from - date - thread
  position), label-register.
- The message body is the subject: full width, Prose register, complete
  when is_whole_message.
- The system's commentary (prefilter, classification) moves out of the
  header into ONE collapsed system line below the message, expandable to
  the current detail. System and message metadata never share a block.
- Actions (assign, correct) live in one footer row.

### Mail list -> threads (owner: 58, API ask below)
The unit a person thinks in is the EXCHANGE, not the message. The list
becomes thread-rooted: one row per provider_thread_id - participants,
latest snippet as the subject, message count as a quiet chip, needs-
attention state. The reader opens the thread: prior messages collapsed to
sender + first line (Timeline register), latest expanded.

### Pipeline row (owner: 58)
The unit is the application. Prominent: company + role. One status
element (the stage). ONE quiet line for the latest evidence ("rejection
email - Mar 3"), not the block. Everything else is the drawer's job.

### The evidence unit (owner: 58; pattern shared with e3's drawers)
Today: seven stacked sentence-rows at one weight. Proposed, three rows:
1. The QUOTE (subject; only when centred on something, as now).
2. ONE provenance line, label-register: domain - date - classified-as +
   confidence - model. Facts, so labels, not sentences.
3. The system line, collapsed: company-reading and its disagreement
   ("read Acme; this application is Acme Corp") expands on tap. The
   no-company / no-passage cases stay one honest line as now.
Actions row unchanged. Nothing epistemically weaker: every current
sentence survives as a label, a collapsed line, or a Hint - the CLAIMS
keep their hedges, they lose their real estate.

### Correction flow (owner: 58)
Entry stays on the evidence unit; the Modal stays; its candidate list
adopts the evidence-unit form so the picker and the thing being corrected
read as the same species.

### Company/source/model drawers (owner: e3)
Already restructured toward this (3960f8a: ruled sections, caveat bound
to figure). Remaining: apply the record-facts register - the label-value
clusters exist; ensure system-voice lines (hedged Datum caveats) collapse
when they exceed one thought.

## Design-language amendment (lands in DESIGN.md per-screen)
- Keep Ramp's bones: tokens, hairlines, no shadows, ledger tables.
- Add Stripe's hierarchy: label-register everywhere a fact renders
  (SectionLabel + value, or the one-line metadata form); ONE prominent
  element per unit; tight within units (space-y-1), generous between
  (space-y-4/6) - the rhythm law already says this; the unit model makes
  it applicable.

## API asks (1c)
1. THREADS LIST: a thread-rooted mail listing - thread_id, participants,
   latest message (snippet + date), message_count, needs_attention -
   paged by latest activity. #235 gives thread retrieval; this is the
   list form. Without it the client fakes threads by grouping a page of
   messages and gets partial threads at page boundaries.
2. Evidence payload already carries what the three-row unit needs; no
   change.
3. Nothing else. #247 (entity decode, block newlines, is_whole_message)
   covers the reader.

## Sequencing
1. Evidence unit (highest leverage: appears in pipeline, mail, assign
   modal) - 58.
2. Mail reader de-duplication + voice separation - 58, unblocked now.
3. Threads - blocked on API ask 1.
4. Pipeline row slimming - 58, after the evidence unit.
5. Drawer system-voice collapse - e3, opportunistic.
