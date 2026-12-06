# Model keys and spending

The instance uses language models to decide which postings reach a board,
to read job mail, and to draft application answers. This page says whose
key pays for what, and how to keep the bill bounded. What each model call
receives is in [telemetry.md](telemetry.md), "Model providers".

## The instance's keys

Keys in `.env` are the instance's own (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
`GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`;
[environment.md](environment.md), "Model providers"). They pay for:

- **The background check every board depends on**: whether a posting is
  still open (and whether it needs a clearance, which boards use only when
  the clearance check is on). Without a key for it, boards stay empty
  ([self-hosting.md](self-hosting.md), "Running without some services").
  The same keys read pay and locations from a posting's page, and
  requirements once that extraction is turned on.
- **Mail classification** for everyone who connects a mailbox.
- **Each person's own AI work** (their filters, managed boards and
  application drafts), for people the instance chooses to pay for (below).

Each background task runs on its own default model when that provider's key
is set, and otherwise on a declared alternate whose key is. OpenAI is the
default for most, so it is the one key to start with. The admin task models
page shows the model each task runs on, lets you choose another, and names
the key a task is missing.

After changing a key in `.env`, run `docker compose up -d` to recreate the
containers with it.

## The weekly spend cap

`weekly_spend_cap_usd`, on the admin config page, caps what the instance's
keys spend in a UTC week, from Monday. It counts everything paid with
those keys, and nothing paid with a person's own key. Once the week's
recorded spend, plus what batches still running at a provider are projected
to cost, would pass it, new model requests stop until the week turns.
Batches already submitted are still collected. It starts at **$20**.

As a guide, measured on one person's instance: the first week reads the
whole starter catalog (about $6) and a mailbox backfill (about $12 for
40,000 messages), and a steady week after that is under $2. More people,
more boards and managed boards cost more. The admin spend page shows what
was spent, by task and by person. `0` turns the cap off, for a deliberate
backfill.

Also set a limit with the provider itself (OpenAI's project budget,
Anthropic's spend limit). The cap counts what the instance recorded, at the
listed prices, and only a provider's own limit holds whatever happens. With
`OPENAI_ADMIN_KEY` or `ANTHROPIC_ADMIN_KEY` set, the spend page also reads
the provider's own figures, and the health check warns when the balance or
the limit's headroom runs low.

To stop all model spending at once, turn on `ai_paused` on the admin config
page. Board reads and page fetches carry on. Turn it off and the work
catches up on postings first seen within `ai_resume_backlog_days` (7 by
default) before the pause ended; older ones are not read.

## People's own work

A person's filters, managed boards and application drafts run on:

1. **Their own key**, when they have saved one under AI & keys on their
   Settings page. It is billed to them, has no cap here, and is not counted
   against the instance's cap. Any of the five providers works, or any
   OpenAI-compatible endpoint (a local server, a gateway).
2. **Otherwise, the instance's keys**, if one of their groups has a budget
   on the Budgets tab of the admin users page. A budget is how many tokens each person in
   that group may use over any seven days (empty for no limit) and,
   optionally, the models they may use. Without a list, a group with a limit
   gets the models in `JOBTRACKER_OWNER_KEY_MODELS`, and a group without one
   gets every model the instance has a key for.

   A new person's groups come from their sign-in provider's groups claim
   (`JOBTRACKER_OIDC_<ID>_GROUPS_CLAIM`) or the proxy's `X-User-Groups`.
   After that they are set by an administrator, on the admin users page or
   with `PUT /api/v1/admin/users/{id}/groups` and a body such as
   `{"groups": ["family"]}`, unless the `groups_follow_identity_provider`
   setting hands them back to the identity provider at every sign-in. The
   admin users page shows each person's groups and id. Administrators are in the administrator group, so a budget for
   that group covers them.
3. **Otherwise, the instance's keys under the default budget**: when no
   group of theirs has a budget, each person may use
   `default_weekly_token_budget` tokens over any seven days (Access on the
   admin config page, 1,000,000 by default) on the models in
   `JOBTRACKER_OWNER_KEY_MODELS`. Set it to zero and such a person is asked
   to add their own key.

Everything on the instance's keys, budgets included, stays inside the
weekly spend cap.
