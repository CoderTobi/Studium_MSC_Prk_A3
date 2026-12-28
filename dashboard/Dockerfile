# Production image of the monitoring dashboard (SvelteKit with adapter-node).
#
# Build:  docker build -t shopping-list-dashboard dashboard/
# Run:    docker run --rm -p 3001:3000 -e BACKEND_URL=<backend URL> shopping-list-dashboard

# ---- build stage --------------------------------------------------------------
FROM node:24-alpine AS build

WORKDIR /app

# Dependencies first, so this layer is cached while only the source changes.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
# The build validates the environment variables. This placeholder is NOT baked in: the
# real value is read when the container starts.
RUN BACKEND_URL=http://backend.invalid npm run build


# ---- runtime stage: only the self-contained server bundle ----------------------
FROM node:24-alpine AS runtime

ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=3000

WORKDIR /app

# The bundle has no runtime dependencies; package.json is needed for "type": "module".
COPY --from=build /app/package.json ./
COPY --from=build /app/build ./build

# Unprivileged user that ships with the node image.
USER node
EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:3000/health').then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]

CMD ["node", "build"]
