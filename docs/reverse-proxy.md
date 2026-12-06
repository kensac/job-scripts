# Reverse proxy

How to serve an instance on your own domain over HTTPS, with Caddy, Traefik
or nginx in front. The install itself is [self-hosting.md](self-hosting.md).

## How traffic flows

An instance is served from one origin, such as `https://jobs.example.com`.
The reverse proxy sends **every request to the web container** (port 3000).
The web app serves the pages and forwards `/api/*` to the api
(`/api/v1/user/jobs` is the api's `/v1/user/jobs`), so the browser, the
browser extension and the web server all reach the api the same way, and the
api's session cookie belongs to your domain.

```
browser, extension ──https──> reverse proxy ──> web:3000 ──/api/*──> api:8000
```

The api does not need to be reachable from outside. Keep its port off the
public interface (see "The api's port" below).

## Settings the instance needs

- **`JOBTRACKER_PUBLIC_URL`** on the api, the worker and the web container:
  the exact origin people open, with `https://`, and no trailing slash, for
  example `https://jobs.example.com`. Mail links, the Gmail and sign-in
  callbacks, invites and the extension's pairing all derive from it, and
  the api refuses a signed-in write whose `Origin` is not this origin (or
  that lacks the session's CSRF token). A mismatch shows up as signing in
  or saving failing with a 403, `CSRF_REFUSED`.
- **`JOBTRACKER_API_URL`** on the web container: the api as the web
  container reaches it, `http://api:8000` on the compose network.
- **HTTPS.** Session cookies are `Secure`, so a browser keeps them only over
  HTTPS (or on `localhost`). Terminate TLS at the proxy.
- **Serving under a path** (`https://example.com/jobs`) needs a web image
  built with the `WEB_BASE_PATH` build argument and the path in
  `JOBTRACKER_PUBLIC_URL`. A subdomain needs neither.

## What the proxy must do

1. **Forward the original host and scheme**: `Host` unchanged, plus
   `X-Forwarded-For`, `X-Forwarded-Proto` and `X-Forwarded-Host`. Caddy and
   Traefik send these by default; nginx needs them set.
2. **Set `X-Forwarded-For` itself rather than append to what the client
   sent.** The api limits sign-in attempts per address, so a client that can
   choose its own address can step around the limit. Caddy and Traefik
   ignore a client's header by default; the nginx example overwrites it.
3. **Stream the live updates.** `/api/v1/events` (each person's tasks and
   board changes) and `/api/v1/admin/events` (the admin task feed) are
   server-sent events: one response held open and written to as things
   happen, with a heartbeat every 15 seconds. The proxy must not buffer
   them, compress them, or close them for being slow. Caddy and Traefik
   flush `text/event-stream` responses as they arrive; nginx needs
   buffering turned off for those paths.
4. **Allow slow responses.** A few admin pages take minutes to compute on a
   large instance, and the web app waits up to 280 seconds for the api. Let
   a response take at least 300 seconds. nginx's default of 60 seconds
   answers those pages with a 504.
5. **Accept request bodies of a few megabytes.** Resumes upload in parts of
   1 MB, and a page report from the extension carries the page's form.
   nginx's default limit of 1 MB is too small.
6. **Leave WebSockets alone.** Nothing uses them.

## Caddy

```
jobs.example.com {
	reverse_proxy web:3000
}
```

That is all: Caddy obtains the certificate, sends the `X-Forwarded-*`
headers, streams server-sent events as they are written, and has no
response timeout by default. Use `127.0.0.1:3000` instead of `web:3000`
when Caddy is not on the compose network and the web port is published on
the host.

## Traefik

Labels on the web service in a `compose.override.yml`, for a Traefik that
watches Docker, shares a network with the web container and has a `websecure`
entry point with a certificate resolver named `letsencrypt`:

```yaml
services:
  web:
    labels:
      - traefik.enable=true
      - traefik.http.routers.jobscripts.rule=Host(`jobs.example.com`)
      - traefik.http.routers.jobscripts.entrypoints=websecure
      - traefik.http.routers.jobscripts.tls.certresolver=letsencrypt
      - traefik.http.services.jobscripts.loadbalancer.server.port=3000
```

Traefik sends the `X-Forwarded-*` headers, replaces a client's own unless
its entry point trusts that client (`forwardedHeaders.trustedIPs`), and
flushes server-sent events immediately. Do not add a compression middleware
to this router: it would hold the events back.

## nginx

```nginx
upstream jobscripts_web {
    server 127.0.0.1:3000;
    keepalive 16;
}

server {
    listen 443 ssl;
    http2 on;
    server_name jobs.example.com;

    ssl_certificate     /etc/letsencrypt/live/jobs.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/jobs.example.com/privkey.pem;

    client_max_body_size 25m;

    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;

    # Live updates: server-sent events, held open for hours.
    location ~ ^/api/v1/(admin/)?events$ {
        proxy_pass http://jobscripts_web;
        proxy_buffering off;
        proxy_cache off;
        gzip off;
        proxy_read_timeout 1h;
    }

    location / {
        proxy_pass http://jobscripts_web;
    }
}

server {
    listen 80;
    server_name jobs.example.com;
    return 301 https://$host$request_uri;
}
```

`proxy_read_timeout` on the events location only has to outlast the gap
between two writes, which the heartbeat keeps at 15 seconds; the hour is
headroom. A stream that ends anyway is reopened by the browser on its own.
The api asks nginx not to buffer the stream (`X-Accel-Buffering: no`), but
the web app does not pass that header on, so the location turns buffering
off itself.

## The api's port

The compose file publishes the api on `API_PORT` (8000) on every interface,
which is how it is reached before the web app is set up. Behind a proxy
nothing outside the machine needs it. Bind it to the loopback interface in
`.env`:

```
API_PORT=127.0.0.1:8000
```

**The caller's address.** The api reads a caller's address from
`X-Forwarded-For` only when the request comes from an address uvicorn
trusts (`FORWARDED_ALLOW_IPS`, by default `127.0.0.1`). Requests reach it
from the web container, so out of the box every caller has the web
container's address, and the per-address sign-in limits are shared by
everyone. With the api's port closed to everything but the web container,
trust the compose network in a `compose.override.yml`:

```yaml
services:
  api:
    environment:
      FORWARDED_ALLOW_IPS: "*"
```

Do this only once the api's port is not reachable from outside: with `*`,
anyone who can reach the api directly can claim any address.

## Checking it

- `https://jobs.example.com/api/v1/version` answers with the release, which
  shows the proxy, the web app and the api are joined up.
- Sign in, then save something (a preference, a filter). A 403 with
  `CSRF_REFUSED` on either means `JOBTRACKER_PUBLIC_URL` is not the origin
  in the address bar.
- `curl -N https://jobs.example.com/api/v1/events` with a signed-in
  session's cookie prints `event: ready` at once and a `:` heartbeat line
  every 15 seconds. Lines arriving in bursts, or only when the request
  ends, mean the proxy is buffering.
