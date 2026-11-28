# Provider catalog and batch readiness

Reviewed November 28, 2026. The executable registry is `src/core/providers/`.
Catalog changes do not change saved models, group grants, enabled boards or
paid results. Rates describe new direct, global API requests, not invoices.

## Current scope

The catalog covers the application's four integrated text providers: OpenAI,
Anthropic, xAI and DeepSeek. It is not a list of every audio, image, video,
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

## Batch contract

| Provider | Vendor support | Published discount | Application transport |
| --- | --- | --- | --- |
| OpenAI | Supported catalog models | 50% | Submit, poll, checkpoint and collect |
| Anthropic | Message Batches | 50% | Submit, poll, checkpoint and collect (core.batch.anthropic_batches) |
| xAI | Grok 4.3 to 4.7 and 4.20 variants | 20% | Not connected |
| xAI | Build 0.1 (retired) | Not supported | Blocked |
| DeepSeek | No integrated batch endpoint | No claimed batch discount | Blocked |

`core.batch_capabilities` separates the vendor's capability from a working
application transport. The router, picker and submission boundary must not
interpret a published discount as permission to send a model to the OpenAI
batch client. Unsupported shared-key scheduled work fails closed, without a
full-price synchronous fallback. Personal-key behavior is unchanged.

### Connecting another collector

xAI is the one vendor with a batch discount and no collector. It accepts JSONL
uploads but uses its own batch state and paginated result envelopes. A
compatible live Chat Completions API does not make its batch responses
compatible with OpenAI. Its documented completion target is best-effort, so the
existing OpenAI 24-hour abandonment rule must not apply.

Like the OpenAI and Anthropic collectors, it needs provider-tagged durable batch
identity, credential selection on recovery, normalized per-request usage,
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
