# Provider catalog and batch readiness

Reviewed November 28, 2026. The executable registry is `src/core/providers/`.
Catalog changes do not change saved models, group grants, enabled boards or
paid results. Rates describe new direct, global API requests, not invoices.

## Current scope

The catalog covers the application's five integrated text providers: OpenAI,
Anthropic, xAI, DeepSeek and Google Gemini. It is not a list of every audio, image, video,
research-only or invitation-only model sold by those vendors. New names are
offered only when their structured text protocol is compatible with the client.
Historical identifiers remain priceable. Provider aliases can change their
underlying model without changing our saved settings.

The November read-only model API checks returned fifteen Claude models, eight
Grok text models, two DeepSeek models, and OpenAI's GPT-6.1 and 6.2 text models.
Claude's Haiku alias is also retained. Grok's specialized multi-agent model is
not offered by the Chat Completions client, and grok-build-0.1, gone from the
model API and the price list, stays priced but off the picker. DeepSeek's two
old Flash names remain accepted aliases at the current Flash price. OpenAI's
healthcare configurations are not offered. Sonnet 4.5's catalog API advertises
extended capacity, but this client does not enable its long-context beta; the
picker reports 200K.

Gemini offers its eight current text models: gemini-4-neon, carbon, argon and
hydrogen, gemini-3.8-flash, 3.6-flash, 3.5-flash-lite and 3.1-flash-lite (which
shuts down 2027-05-07). gemini-2.5-pro and 2.5-flash, shut down or rerouted on
2026-12-01, and the preview, TTS, live, image and robotics models are not
offered. Live calls use Google's OpenAI-compatible Chat Completions endpoint
with a strict schema; Gemini drops schema keywords it does not support (such
as minLength) rather than refusing them. Thinking cannot be turned off on
Gemini 3 or 4, so `none` is refused, and temperature is never sent. Gemini 3.x
context and output limits were not stated on the pages read and stay
unverified. No Gemini fact was probed live: no key was available on
2026-11-28.

The strict-schema chat path sends the declared reasoning effort, as the
json_object path always did. It used to drop it, so xAI ran at the vendor's
default effort; a model with no published effort (the grok-4.20 variants,
grok-build-0.1) still sends none.

## Batch contract

| Provider | Vendor support | Published discount | Application transport |
| --- | --- | --- | --- |
| OpenAI | Supported catalog models | 50% | Submit, poll, checkpoint and collect |
| Anthropic | Message Batches | 50% | Submit, poll, checkpoint and collect (core.batch.anthropic_batches) |
| xAI | Grok 4.3 to 4.7 and 4.20 variants | 20% | Not connected |
| xAI | Build 0.1 (retired) | Not supported | Blocked |
| DeepSeek | No integrated batch endpoint | No claimed batch discount | Blocked |
| Gemini | Native Batch API, every offered model | 50% | Submit, poll, checkpoint and collect (core.batch.gemini_batches) |

`core.batch_capabilities` separates the vendor's capability from a working
application transport; `TRANSPORTS` names the vendors with a collector. The router, picker and submission boundary must not
interpret a published discount as permission to send a model to the OpenAI
batch client. Unsupported shared-key scheduled work fails closed, without a
full-price synchronous fallback. Personal-key behavior is unchanged.

### The Gemini collector

Google's OpenAI-compatible batch endpoint cannot upload or download files, so
the collector speaks the native Batch API over REST (google-genai 3.6.1 drops
the job's `batchStats`, which the poller records). Against the requirements
below: a batch name starts `batches/`, so the id alone picks the collector and
its key (`GEMINI_API_KEY`) on recovery; `usageMetadata` is normalized with
thinking billed as output; a cancelled or failed job is collected for what it
finished; receipts are deduplicated by the shared `(provider_batch_id,
custom_id)` ledger key; an unparsable answer keeps its usage; and a Gemini
batch is judged by Gemini's own 48-hour expiry, never OpenAI's 24 hours, since
its 24-hour target is best effort. The bounded submit/collect smoke test
below has not been run, because no account was configured on 2026-11-28.
Shared-key work reaches Gemini only on a host holding `GEMINI_API_KEY`
(`routing.server_key`), so run the smoke test when the key is first set and
before adding a Gemini model to any allowlist or fallback chain.

### Connecting another collector

xAI is the one remaining vendor with a batch discount and no collector. It accepts JSONL
uploads but uses its own batch state and paginated result envelopes. A
compatible live Chat Completions API does not make its batch responses
compatible with OpenAI. Its documented completion target is best-effort, so the
existing OpenAI 24-hour abandonment rule must not apply.

Like the OpenAI, Anthropic and Gemini collectors, it needs provider-tagged
durable batch identity, credential selection on recovery, normalized per-request usage,
partial collection, duplicate receipt protection and accounting for paid parse
failures. A model switch must not change which provider collects an
already-submitted batch. Transport readiness should change only after these
behaviors are tested and a bounded submit/collect smoke test succeeds on the
configured account.

## Pricing boundaries

GPT-5.6, GPT-6, 6.1 and 6.2 use the long-context tier above 272K input tokens. Grok's long
tier starts at 200K. These thresholds apply per request, never to the sum of a
batch. Aggregate usage without request boundaries remains unknown.

Anthropic's input count excludes cache reads and cache creation. The live
adapter adds these into the normalized input total and retains the separate
counters. Five-minute and one-hour cache-write rates are exposed independently;
explicit Anthropic cache creation is not enabled by this change. A write receipt
without a supported lifetime-aware rate remains unpriced, never free.

Gemini prices are one tier per model, and output includes thinking tokens.
Announced increases are modeled as dated rate changes (`Rates.changes`):
gemini-4-carbon and argon double on 2026-12-01, gemini-3.8-flash and 3.6-flash
on 2027-01-01. The pages give a date without a time, taken as 00:00 UTC. A call
is priced at the rates in force at its time; a caller that passes no time is
priced at the rates in force when it is recorded. The model picker shows the
rates in force now and the date of the next announced change.

DeepSeek's weekday peak windows and off-peak factor are modeled. Chinese public
holiday exceptions are not modeled, so the estimate can overstate the bill on
those dates. Stored costs are not repriced by this catalog update.

## Official references

- [OpenAI model catalog](https://developers.openai.com/api/docs/models)
- [OpenAI pricing](https://developers.openai.com/api/docs/pricing)
- [Claude pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [Claude batch processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing)
- [xAI pricing](https://docs.x.ai/developers/pricing)
- [xAI batch processing](https://docs.x.ai/developers/advanced-api-usage/batch-api)
- [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)
- [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)
- [Gemini models](https://ai.google.dev/gemini-api/docs/models)
- [Gemini thinking](https://ai.google.dev/gemini-api/docs/thinking)
- [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)
- [Gemini batch mode](https://ai.google.dev/gemini-api/docs/batch-api)
- [Gemini caching](https://ai.google.dev/gemini-api/docs/caching)
- [Gemini API errors](https://ai.google.dev/gemini-api/docs/api-errors)
