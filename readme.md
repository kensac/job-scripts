<div align="center">

# Job Scripts

**A job search tracker. Every job board you care about in one place,
narrowed by AI to the roles you want, with your applications tracked from
your inbox.**

**[See the public job boards at jobs.kanishksachdev.com](https://jobs.kanishksachdev.com/lists)**

[![CI](https://github.com/kensac/job-scripts/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kensac/job-scripts/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-architecture-informational.svg)](docs/architecture.md)
[![Container image](https://img.shields.io/badge/image-ghcr.io-2496ED.svg?logo=docker&logoColor=white)](https://github.com/kensac/job-scripts/pkgs/container/job-scripts)

[Public boards](https://jobs.kanishksachdev.com/lists) ·
[How it works](docs/architecture.md) ·
[Contributing](CONTRIBUTING.md) ·
[Running your own](#running-your-own)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/board-dark.png">
  <img alt="The board: open roles from subscribed job boards, with company, location, pay, role and dates" src="docs/images/board.png">
</picture>

## What it does

Job hunting means checking dozens of career pages, reading postings that
turn out to be closed or senior or need a clearance, and keeping a
spreadsheet of where you applied and who wrote back. Job Scripts does that
work for you.

It reads the job boards you subscribe to, asks a model which postings are
still open and which match what you are looking for, and gives you one board
of what is left. It reads your job mail to see what you applied to and where
each application stands. A browser extension fills application forms from
your profile, and you check and submit them yourself.

The hosted version runs at
[jobs.kanishksachdev.com](https://jobs.kanishksachdev.com), where anyone can
browse the [public job boards](https://jobs.kanishksachdev.com/lists);
accounts there are by invite. The project is
open source and built in public: all the code is here, and if you would
rather run your own copy you can ([Running your own](#running-your-own)).

## Features

- **One board from many sources.** Greenhouse, Lever, Ashby, Workday and
  about forty more applicant tracking systems, the career sites of several
  large employers, and the community job lists kept on GitHub and Airtable.
  A starter catalog of well-known employers gets a new instance going.
- **Filters written in plain words.** "Roles for someone with zero to three
  years of experience" is a filter. A model answers it for each posting, and
  postings that are closed are dropped before you see them. An instance can
  also turn on a check that drops roles needing a security clearance or
  citizenship, or that will not sponsor a visa.
- **Applications tracked from your mail.** Connect any mailbox over IMAP, or
  Gmail once the instance has a Google OAuth client, or import an mbox or
  Outlook archive. Each message is read as an acknowledgement, an interview
  invitation, a rejection or an offer, and tied to the application it
  belongs to.
- **A pipeline and stats.** Every application, its stage and the mail behind
  it, plus your pace, reply rate and which sources lead anywhere.
- **Form filling.** A Chrome extension fills application forms from your
  profile, remembered answers and drafted responses.
- **Spend you control.** Background work is batched and routed to the
  cheapest model that can do it. Each person has a weekly token budget on
  the instance's keys, the instance has a weekly dollar cap, and an
  administrator can pause every paid call at once. OpenAI, Anthropic,
  Gemini, DeepSeek and xAI are supported, and a person can bring their own
  key.
- **Accounts for a group.** Built-in email and password accounts, or sign-in
  through your own OpenID Connect provider once you configure one; invites;
  and an admin area for sources, models, spend and the worker fleet.
- **Nothing phoned home.** An instance sends no telemetry and no usage
  statistics. It talks to the job boards and model providers you configure,
  and to nothing else until you set it up ([what it sends](docs/telemetry.md)).

<table>
  <tr>
    <td width="50%"><img alt="Pipeline: every application with its stage, date applied and last reply" src="docs/images/pipeline.png"><br><b>Pipeline.</b> Every application and the mail behind its stage.</td>
    <td width="50%"><img alt="Mail: each job message, what it was read as, and the application it reached" src="docs/images/mail.png"><br><b>Mail.</b> What arrived, what it was read as, and where it went.</td>
  </tr>
  <tr>
    <td width="50%"><img alt="Stats: postings on the board, applications this week, offers, rejections and replies by source" src="docs/images/stats.png"><br><b>Stats.</b> Your pace, your replies and which sources pay off.</td>
    <td width="50%"><img alt="Filters: how a posting reaches the board, and a filter written in plain words" src="docs/images/filters.png"><br><b>Filters.</b> Describe what you want in your own words.</td>
  </tr>
</table>

## Running your own

You don't need to: the hosted version is the one to use. If you want your
own copy anyway, it needs one machine with Docker (Compose 2.24 or newer) and a model provider key:

```bash
mkdir jobscripts && cd jobscripts
curl -fsSLO https://raw.githubusercontent.com/kensac/job-scripts/main/docker-compose.yml
curl -fsSL -o .env https://raw.githubusercontent.com/kensac/job-scripts/main/example.env
sed -i.bak "s|^APP_ENCRYPTION_KEY=.*|APP_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" .env
sed -i.bak "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" .env
rm .env.bak
echo "OPENAI_API_KEY=sk-..." >> .env    # your model provider key
docker compose pull && docker compose up -d
```

Then open http://localhost:3000 (set `WEB_PORT` in `.env` if another
program already uses port 3000) and create an account. The first account is
the administrator of your copy. A new instance reads no job boards until one is added:
the setup page at `/admin/setup` adds a starter catalog of well-known
employers' boards in one step ([First run](docs/self-hosting.md#first-run)).
Subscribe to the boards you want, and your board fills as the checks run.

This runs the web app, the API, a worker, Postgres with pgvector and a
nightly database backup. Keep `.env` with your backups: its
`APP_ENCRYPTION_KEY` encrypts the provider keys people save.

## Documentation

| Guide | What it covers |
|---|---|
| [Your account](docs/accounts.md) | Deleting your account, and what that removes and keeps |
| [Self-hosting](docs/self-hosting.md) | Install, first run, upgrades, backups, your own database or storage, running several workers |
| [Reverse proxy](docs/reverse-proxy.md) | Serving an instance on your own domain over HTTPS with Caddy, Traefik or nginx |
| [Mail](docs/mail.md) | Connecting Gmail with your own OAuth client, or any mailbox over IMAP |
| [Models and spending](docs/models.md) | Whose key pays for what, and how to cap the bill |
| [Telemetry](docs/telemetry.md) | Everything an instance sends off the machine, and where |
| [Browser extension](extension/README.md) | Installing and pairing the form-filling extension |
| [Environment reference](docs/environment.md) | Every setting, whether it is required, and its default |
| [Releases](docs/releasing.md) | Versions, image tags and what a release carries |

## How it's built

A FastAPI service and any number of workers share one Postgres database,
which also holds the job queue: workers claim tasks with
`FOR UPDATE SKIP LOCKED`, and scheduling needs no leader. Workers pull the
boards, fetch posting pages (with Chromium for the pages that need a
browser), and send model work through provider batch APIs. The web app is
Next.js, in [web/](web/), and the extension is in [extension/](extension/).
Large payloads go to a directory or any S3-compatible store.

[docs/architecture.md](docs/architecture.md) walks through the processes, a
posting's path to a board, the mail pipeline, model calls, and where the code
for each lives.

## Contributing

Bug reports, fixes and new job board formats are welcome.
[CONTRIBUTING.md](CONTRIBUTING.md) covers setting up a checkout, the checks
to run before you push, and how a pull request is reviewed and released. The
engineering rules every change follows are in [AGENTS.md](AGENTS.md) and
[docs/agents/](docs/agents/).

## Security

Please report vulnerabilities privately through a
[GitHub security advisory](https://github.com/kensac/job-scripts/security/advisories/new),
not in a public issue. [SECURITY.md](SECURITY.md) has the details and the
supported versions.

## License

[MIT](LICENSE).
