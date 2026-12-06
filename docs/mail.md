# Reading job mail

The tracker reads a person's job-search mail to record what they applied to
and where each application stands. A mailbox is connected one of two ways:

- **Gmail**, over Google's API. The instance needs a Google OAuth client of
  its own, set up once by whoever runs it (below). Then each person chooses
  Connect Gmail on their Settings page.
- **IMAP**, for any other provider (or Gmail without an OAuth client). Each
  person gives their server and an app password. The instance needs no setup.

Either way the mailbox is only read, never changed, and new mail is read
every scheduler cycle. Older mail, or mail from a mailbox that is gone, can
be imported once from an export file (below). What the instance does with
the messages, including which go to a model, is in
[telemetry.md](telemetry.md), "Model providers".

## Setting up a Google OAuth client

Do this once per instance. It needs `JOBTRACKER_PUBLIC_URL` set to the
address people open the instance at ([environment.md](environment.md)).

1. In the [Google Cloud console](https://console.cloud.google.com/), create
   a project (or pick one), then enable the **Gmail API** under APIs &
   Services, Library.
2. Under Google Auth Platform (APIs & Services, OAuth consent screen),
   configure the consent screen:
   - **Audience.** Choose **Internal** if every person who will connect
     Gmail is in your Google Workspace organization. Otherwise choose
     **External** and add each person's address as a test user.
   - **Data access.** Add the scope
     `https://www.googleapis.com/auth/gmail.readonly`, the only one the
     instance asks for.
3. Under Clients, create an OAuth client of type **Web application**, with
   one authorized redirect URI: your `JOBTRACKER_PUBLIC_URL` followed by
   `/settings/gmail/callback`, for example
   `https://jobs.example.com/settings/gmail/callback`. It must match
   exactly, scheme and any base path included. No JavaScript origin is
   needed.
4. Put the client's id and secret in `.env` and restart:

   ```
   GOOGLE_OAUTH_CLIENT_ID=1234-abc.apps.googleusercontent.com
   GOOGLE_OAUTH_CLIENT_SECRET=GOCSPX-...
   ```

   ```
   docker compose up -d
   ```

**Testing mode expires connections after seven days.** While an External
app's publishing status is Testing, Google ends its grants a week after they
are made, and the Settings page asks the person to reconnect. To stop that,
publish the app (Audience, Publish app). Because `gmail.readonly` is a
restricted scope, Google then shows an "unverified app" warning on the
consent screen and limits the app to 100 people until it passes Google's
verification. For an instance run for yourself, your household or a small
group, the warning is expected: choose Advanced, then continue. An Internal
app has neither limit.

**Who may connect Gmail.** The `gmail_connect_groups` setting on the admin
config page lists the groups whose members may. It starts as the
administrator groups only. Set it to `["*"]` to let everyone connect, or to
the groups you give people on the admin users page.

**If connecting fails**:

- `redirect_uri_mismatch` from Google: the redirect URI on the client is not
  exactly `JOBTRACKER_PUBLIC_URL` plus `/settings/gmail/callback`.
- `access_denied`: an External app in Testing, and the person is not on its
  test users list.
- No Gmail row on the Settings page: the person is not in
  `gmail_connect_groups`, or `JOBTRACKER_PUBLIC_URL` is unset.
- `GMAIL_NOT_CONFIGURED`: `GOOGLE_OAUTH_CLIENT_ID` or
  `GOOGLE_OAUTH_CLIENT_SECRET` is unset.

## Connecting a mailbox over IMAP

Any provider that offers IMAP works: Outlook.com, Yahoo, iCloud, Fastmail,
a mail server of your own, and Gmail itself.
Most providers want an **app password** rather than your account password
when signing in from an app. Create one in the provider's security settings:

| Provider | Server | Port | Security |
|---|---|---|---|
| Gmail | `imap.gmail.com` | 993 | TLS |
| Outlook.com | `outlook.office365.com` | 993 | TLS |
| Yahoo | `imap.mail.yahoo.com` | 993 | TLS |
| iCloud | `imap.mail.me.com` | 993 | TLS |
| Fastmail | `imap.fastmail.com` | 993 | TLS |

The server must be reachable from the instance at a public address, and the
connection is always encrypted: implicit TLS (`tls`, usually port 993) or
STARTTLS (`starttls`, usually 143). There is no unencrypted mode.

**Which folders are read.** Unless the person chooses, INBOX, plus All Mail
where the server has one. Choosing folders that hold only job-search mail
keeps the rest of the mailbox from being read.

The web app has no form for this yet, so a mailbox is connected through the
API, from the browser where you are signed in. Open the instance, open the
browser's developer console (F12), and check the details first; this lists
the folders and stores nothing:

```js
const imap = {
  host: 'imap.fastmail.com', port: 993, security: 'tls',
  username: 'you@example.com', password: 'your-app-password',
}
const call = (path, body) => fetch('/api/v1/user/imap' + path, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
}).then((r) => r.json())
await call('/test', imap)
```

Then connect, optionally naming folders from that list:

```js
await call('', { ...imap, folders: ['INBOX', 'Jobs'] })
```

The first read starts at once. `/api/v1/user/imap/status` shows how each
folder is doing, and a `DELETE` to `/api/v1/user/imap` disconnects. A refusal
names the field to fix: `IMAP_AUTH_FAILED` (the username or app password),
`IMAP_HOST_REFUSED` (the server is not at a public address),
`IMAP_FOLDER_MISSING`, `IMAP_UNREACHABLE` or `IMAP_TLS_UNAVAILABLE`.

## Importing a mail archive

Mail from before the mailbox was connected, or from a mailbox that is no
longer around, comes in from an export file: a Google Takeout `.mbox` (also
`.mbx`, or the Takeout `.zip`) or an Outlook for Mac `.olm`. An administrator
runs the import from the command line, inside the instance, for one person's
account:

```
docker compose cp mail.mbox worker:/data/mail.mbox
docker compose exec worker python -m api.mail.archive_import you@example.com /data/mail.mbox
```

The first argument is the email the account signs in with; the second is the
file's path as the container sees it. The import reads the file where it is,
prints its progress, and ends with the number of messages written. A large
archive takes a while; keep the terminal open. If it stops partway, run the
same command again: messages already stored are matched by their Message-ID
and not stored twice. Overlapping archives, and an archive that overlaps the
connected mailbox, are deduplicated the same way.

When mail classification is on, the import then queues the messages for it. When
the file is no longer needed, remove it from the data volume:

```
docker compose exec worker rm /data/mail.mbox
```
