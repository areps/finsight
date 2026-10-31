FROM node:22-alpine AS build
WORKDIR /app
RUN corepack enable
# rewrites are resolved at build time
ARG FINSIGHT_API_INTERNAL_URL=http://api:8000
ENV FINSIGHT_API_INTERNAL_URL=$FINSIGHT_API_INTERNAL_URL NEXT_TELEMETRY_DISABLED=1
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
