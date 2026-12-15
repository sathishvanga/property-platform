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
# Standalone output: server.js plus only the modules it needs. No static assets are served
# (every page is plain HTML from a route handler).
COPY --from=build --chown=site:site /app/.next/standalone ./
USER site
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
  CMD wget -q -O /dev/null http://127.0.0.1:3000/robots.txt || exit 1
CMD ["node", "server.js"]
