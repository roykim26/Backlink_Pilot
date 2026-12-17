# Dockerfile for BacklinkPilot web (Next.js standalone).
FROM node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4 AS deps
WORKDIR /app
RUN corepack enable && corepack prepare pnpm@11.7.0 --activate
ARG NPM_REGISTRY=https://registry.npmjs.org/
COPY package.json pnpm-lock.yaml ./
RUN pnpm config set registry "${NPM_REGISTRY}" && pnpm install --frozen-lockfile

FROM node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4 AS builder
WORKDIR /app
RUN corepack enable && corepack prepare pnpm@11.7.0 --activate
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
ARG API_INTERNAL_URL=http://api:8101
ENV API_INTERNAL_URL=$API_INTERNAL_URL
RUN pnpm build

FROM node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4 AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME=0.0.0.0
RUN addgroup -S -g 1001 nodejs && adduser -S -u 1001 -G nodejs nextjs
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public
USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
