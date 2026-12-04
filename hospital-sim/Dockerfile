FROM node:24-alpine

WORKDIR /app
ENV COREPACK_HOME=/opt/corepack

COPY hospital-sim/package.json hospital-sim/pnpm-lock.yaml ./
RUN corepack pnpm install --frozen-lockfile

COPY hospital-sim/ ./
COPY platelets/data/sim/*.csv /platelets/data/sim/
RUN corepack pnpm build \
    && mkdir -p data \
    && chown -R node:node data .next

ENV NODE_ENV=production
USER node
EXPOSE 3000

CMD ["sh", "-c", "corepack pnpm seed:platelets && exec node node_modules/next/dist/bin/next start --hostname 0.0.0.0"]
