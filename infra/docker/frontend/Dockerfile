# syntax=docker/dockerfile:1

FROM node:22-slim AS base
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

# --- deps: install dependencies, cached separately from app code ---
FROM base AS deps
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

# --- development: hot-reload dev server, source mounted at runtime ---
FROM deps AS development
COPY frontend/ .
EXPOSE 3000
CMD ["npm", "run", "dev"]

# --- builder: production build ---
FROM deps AS builder
COPY frontend/ .
RUN npm run build

# --- production: minimal runtime image, standalone Next.js output ---
FROM base AS production
RUN groupadd --system app && useradd --system --gid app --create-home app
COPY --from=builder --chown=app:app /app/public ./public
COPY --from=builder --chown=app:app /app/.next/standalone ./
COPY --from=builder --chown=app:app /app/.next/static ./.next/static
USER app
EXPOSE 3000
ENV PORT=3000 HOSTNAME=0.0.0.0
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD node -e "fetch('http://localhost:3000').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "server.js"]
