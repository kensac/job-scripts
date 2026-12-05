# The web app as a standalone Next.js server. Build from web/:
#   docker build -t jobtracker-web web/
# It holds no accounts and no credential: at run time it needs only
# JOBTRACKER_API_URL (where the API answers, from this container) and
# JOBTRACKER_PUBLIC_URL (the instance's own URL, base path included).
FROM node:24-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .

# Compiled into the routes and the browser bundle, so they are build
# arguments: a running container cannot change them.
#   WEB_BASE_PATH            serve under a path ('/jobs') instead of '/'
#   NEXT_PUBLIC_POSTHOG_KEY  browser analytics, off when empty
#   NEXT_PUBLIC_POSTHOG_HOST its ingest host
#   NEXT_PUBLIC_RELEASE      the build's name, set by the build workflow
ARG WEB_BASE_PATH=""
ARG NEXT_PUBLIC_POSTHOG_KEY=""
ARG NEXT_PUBLIC_POSTHOG_HOST=""
ARG NEXT_PUBLIC_RELEASE=unknown
ENV WEB_BASE_PATH=${WEB_BASE_PATH} \
    NEXT_PUBLIC_POSTHOG_KEY=${NEXT_PUBLIC_POSTHOG_KEY} \
    NEXT_PUBLIC_POSTHOG_HOST=${NEXT_PUBLIC_POSTHOG_HOST} \
    NEXT_PUBLIC_RELEASE=${NEXT_PUBLIC_RELEASE} \
    NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:24-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f
WORKDIR /web
# The base path the build compiled in, for the health check's URL.
ARG WEB_BASE_PATH=""
ENV WEB_BASE_PATH=${WEB_BASE_PATH} \
    NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
# The standalone output is the server and exactly the modules it traced;
# the static assets and the message catalog sit beside it.
COPY --from=build --chown=node:node /web/.next/standalone ./
COPY --from=build --chown=node:node /web/.next/static ./.next/static
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD node -e "fetch('http://127.0.0.1:'+process.env.PORT+(process.env.WEB_BASE_PATH||'')+'/.well-known/security.txt').then(r=>process.exit(r.ok?0:1),()=>process.exit(1))"
CMD ["node", "server.js"]
