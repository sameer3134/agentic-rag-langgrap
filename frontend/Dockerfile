# syntax=docker/dockerfile:1
# Build context is the repository root (npm workspace): docker build -f frontend/Dockerfile .
FROM node:22-alpine AS deps
WORKDIR /repo
COPY package.json package-lock.json ./
COPY frontend/package.json frontend/package.json
RUN npm ci --workspace frontend --include-workspace-root=false

FROM node:22-alpine AS build
WORKDIR /repo
COPY --from=deps /repo/node_modules node_modules
COPY package.json package-lock.json ./
COPY frontend frontend
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run build --workspace frontend

FROM node:22-alpine AS runtime
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
WORKDIR /repo
RUN addgroup -S -g 10001 app && adduser -S -u 10001 -G app app
# Next's standalone output (traced from the workspace root) mirrors the repo layout.
COPY --from=build --chown=app:app /repo/frontend/.next/standalone ./
COPY --from=build --chown=app:app /repo/frontend/.next/static ./frontend/.next/static
USER app
EXPOSE 3000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD wget -qO- http://127.0.0.1:3000/ >/dev/null || exit 1

CMD ["node", "frontend/server.js"]
