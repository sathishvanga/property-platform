# syntax=docker/dockerfile:1.7
FROM node:20.11.1-alpine3.19 AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:20.11.1-alpine3.19
RUN addgroup -S site && adduser -S -G site -u 10001 site
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
# Standalone output: server.js plus only the modules it needs. Every page is plain HTML from a
# route handler, so there is no `.next/static` to serve. Standalone output leaves `public/` out,
# and the pages need it: the stylesheet, the script, the fonts and a few fixed photographs are in
# `public/site-assets/` (see src/lib/assets.ts), so it is copied beside the server.
COPY --from=build --chown=site:site /app/.next/standalone ./
COPY --from=build --chown=site:site /app/public ./public
USER site
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD wget -q -O /dev/null http://127.0.0.1:3000/robots.txt || exit 1
CMD ["node", "server.js"]
