# nginx for both front ends. Build from the repo root: docker build -f docker/web/Dockerfile .
# Only the files the pages need are copied, so server.js is not downloadable.
FROM nginx:1.28-alpine
COPY docker/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY docker/web/backend.inc /etc/nginx/backend.inc
COPY customer-app/index.html customer-app/app.js customer-app/style.css /srv/customer/
COPY ops-app/index.html ops-app/app.js ops-app/claim.js ops-app/copilot.js ops-app/admin.js ops-app/style.css /srv/ops/
# colours, icons and helpers, the same for both pages
COPY shared/ /srv/customer/shared/
COPY shared/ /srv/ops/shared/
EXPOSE 3000 3001
HEALTHCHECK --interval=5s --timeout=3s --retries=6 \
  CMD wget -q --spider http://127.0.0.1:3000/ && wget -q --spider http://127.0.0.1:3001/
