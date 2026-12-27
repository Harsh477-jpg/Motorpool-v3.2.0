FROM node:22-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG VITE_TILE_URL=
ARG VITE_TILE_ATTRIBUTION=
RUN npm run build

FROM nginx:alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY headers.conf /etc/nginx/headers.conf
COPY --from=build /web/dist /usr/share/nginx/html
