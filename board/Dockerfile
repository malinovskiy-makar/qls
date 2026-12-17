# Сервис доски: сборка клиента и сервер синхронизации в одном маленьком образе.
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY build.mjs ./
COPY client ./client
COPY server ./server
RUN node build.mjs && npm prune --omit=dev

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production BOARD_PORT=8090 BOARD_BASE=/board BOARD_DATA_DIR=/data
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/public ./public
COPY package.json ./
COPY server ./server
COPY client/provider.js client/model.js client/geom.js ./client/
# Доски лежат в томе /data; процесс работает не от root.
RUN mkdir -p /data && chown node:node /data
USER node
VOLUME /data
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:8090/board/healthz || exit 1
CMD ["node", "server/server.mjs"]
