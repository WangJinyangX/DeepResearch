FROM node:22.23.4-alpine@sha256:fe4f6d74e20370acb04ad889077d14d0f64a9c8ea6a42bc60cddf1e844699914 AS build
WORKDIR /ui
COPY package.json package-lock.json ./
RUN npm config set maxsockets 1 \
 && npm config set fetch-retries 4 \
 && npm config set fetch-retry-mintimeout 1000 \
 && npm config set fetch-retry-maxtimeout 8000 \
 && for attempt in 1 2 3; do npm ci --no-audit --no-fund --prefer-offline && exit 0; sleep $((attempt * 3)); done; exit 1
COPY . .
RUN (sha256sum Dockerfile .dockerignore package.json package-lock.json index.html vite.config.ts tsconfig*.json nginx.conf; find src public docker \( -type d -name __pycache__ -prune \) -o \( -type f ! -name '*.pyc' ! -name '*.pyo' -print0 \) | sort -z | xargs -0 sha256sum) > /ui/source-fingerprint.txt
RUN npm run build
RUN find dist -type f -print0 | sort -z | xargs -0 sha256sum > /ui/dist-fingerprint.txt

FROM debian:trixie-slim@sha256:38a76d01668772e381ad2826d876627c89e7133e2f8a0f5d567306798b0f2a16 AS wolfi-runtime-builder
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 openssl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY docker/wolfi-packages.lock.json docker/wolfi.apko.yaml docker/wolfi_build.py docker/apko-source-tool-signature.json ./
RUN python3 wolfi_build.py fetch
# apko command, input directory and tag are all fixed; no registry publishing, network, shared daemon or host paths.
RUN --network=none apko=/work/apko; python3 wolfi_build.py verify-apko && test -x "$apko" \
 && mkdir /work/oci /work/sbom \
 && "$apko" lock /work/wolfi.apko.yaml --arch amd64 --output /work/resolved.lock.json \
 && "$apko" build /work/wolfi.apko.yaml deepresearch-web-base:locked /work/oci/ \
      --arch amd64 --lockfile /work/resolved.lock.json --sbom-path /work/sbom --vcs=false --offline \
 && python3 wolfi_build.py materialize

FROM scratch
COPY --from=wolfi-runtime-builder /out/rootfs/ /
COPY docker/nginx-main.conf /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY docker/web-entrypoint.sh /usr/local/bin/deepresearch-web-start
COPY --from=build /ui/dist /usr/share/nginx/html
COPY --from=build /ui/source-fingerprint.txt /etc/deepresearch/source-fingerprint.txt
COPY --from=build /ui/dist-fingerprint.txt /etc/deepresearch/dist-fingerprint.txt
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    OIDC_CONNECT_ORIGINS=http://localhost:8180 NGINX_DNS_RESOLVER=127.0.0.11 NGINX_ENVSUBST_FILTER=^(OIDC_CONNECT_ORIGINS|NGINX_DNS_RESOLVER)$
EXPOSE 80
STOPSIGNAL SIGQUIT
ENTRYPOINT ["/usr/bin/busybox","sh","/usr/local/bin/deepresearch-web-start"]
CMD ["/usr/bin/nginx","-g","daemon off;"]
