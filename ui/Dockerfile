# Build from the repository root:  docker build -f ui/Dockerfile -t invoice-ui:1.0.0 .
FROM --platform=$BUILDPLATFORM node:24-alpine AS build
WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY ui/ .
RUN npm run build

# This nginx image runs without root and fills ${API_URL} in the template at the start.
FROM nginxinc/nginx-unprivileged:1.29-alpine
COPY ui/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /ui/dist /usr/share/nginx/html
EXPOSE 8080
