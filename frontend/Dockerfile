FROM node:24-alpine AS dev
WORKDIR /app
RUN chown node /app
USER node
COPY --chown=node package*.json ./
RUN npm ci
COPY --chown=node . .
CMD ["npm","run","dev","--","--host","0.0.0.0"]
FROM dev AS build
RUN npm run build
FROM nginxinc/nginx-unprivileged:1.29-alpine AS production
COPY --from=build /app/dist /usr/share/nginx/html
