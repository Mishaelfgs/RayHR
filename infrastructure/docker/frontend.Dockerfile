FROM node:22-alpine AS deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

FROM node:22-alpine AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY frontend/ ./
# RAYHR_API_URL is read when rewrites are built; set it to the backend's in-network address.
ARG RAYHR_API_URL=http://backend:8000
ENV RAYHR_API_URL=$RAYHR_API_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:22-alpine AS runtime
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN adduser -S -u 1001 rayhr
COPY --from=build --chown=rayhr /app/.next/standalone ./
COPY --from=build --chown=rayhr /app/.next/static ./.next/static
USER rayhr
EXPOSE 3000
CMD ["node", "server.js"]
