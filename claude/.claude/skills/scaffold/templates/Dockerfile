# One image: the Astro Node server (dist/) plus the migration script (run as the Fly release command).
# Configuration comes from environment variables only; nothing secret is baked in.
FROM node:26-slim AS base
ENV PNPM_HOME=/pnpm
# Node 25+ no longer bundles corepack, so install pnpm directly.
RUN npm install -g pnpm@9.15.9
WORKDIR /app

FROM base AS build
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile --ignore-scripts --prod=false
COPY . .
RUN pnpm build

FROM base
ENV NODE_ENV=production HOST=0.0.0.0 PORT=3000
COPY package.json pnpm-lock.yaml ./
# --prod=false: NODE_ENV=production would otherwise skip devDependencies. tsx runs the TypeScript migration script.
RUN pnpm install --frozen-lockfile --ignore-scripts --prod=false
COPY src src
COPY drizzle drizzle
COPY tsconfig.json ./
COPY --from=build /app/dist dist
USER node
EXPOSE 3000
CMD ["node", "dist/server/entry.mjs"]
