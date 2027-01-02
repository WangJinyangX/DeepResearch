FROM node:22.24.0-alpine3.25@sha256:b68355f52e69a1401b0dfa53f8655f4fe906cf92729e6a5a4b25966de109c975 AS build
RUN apk add --no-cache --upgrade --repositories-file /dev/null \
    --repository https://dl-cdn.alpinelinux.org/alpine/v3.25/main \
    'busybox>=1.38.0-r13' 'busybox-binsh>=1.38.0-r13' 'ssl_client>=1.38.0-r13'
ADD --checksum=sha256:ee5fc68e724c4bdba38db9d96d9c661d4e736e4be7001ae44d2fbbaa52159514 https://registry.npmjs.org/npm/-/npm-11.21.3.tgz /tmp/npm.tgz
RUN --network=none rm -rf /usr/local/lib/node_modules/npm \
 && mkdir /usr/local/lib/node_modules/npm \
 && tar -xzf /tmp/npm.tgz -C /usr/local/lib/node_modules/npm --strip-components=1 \
 && test "$(npm --version)" = 11.21.3
WORKDIR /ui
COPY package.json package-lock.json ./
RUN npm config set maxsockets 1 \
 && npm config set fetch-retries 4 \
 && npm config set fetch-retry-mintimeout 1000 \
 && npm config set fetch-retry-maxtimeout 8000 \
 && for attempt in 1 2 3; do npm ci --no-audit --no-fund --prefer-offline && node -e "import('vite')" && exit 0; sleep $((attempt * 3)); done; exit 1
COPY . .
RUN (sha256sum Dockerfile .dockerignore package.json package-lock.json index.html vite.config.ts tsconfig*.json nginx.conf; find src public docker \( -type d -name __pycache__ -prune \) -o \( -type f ! -name '*.pyc' ! -name '*.pyo' -print0 \) | sort -z | xargs -0 sha256sum) > /ui/source-fingerprint.txt
RUN npm run build
RUN find dist -type f -print0 | sort -z | xargs -0 sha256sum > /ui/dist-fingerprint.txt

# An optional named build context can supply the same signed inputs locally.
FROM scratch AS wolfi-inputs
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS wolfi-runtime-builder
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 openssl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY docker/wolfi-packages.lock.json docker/wolfi.apko.yaml docker/wolfi_build.py docker/apko-source-tool-signature.json ./
RUN --mount=type=bind,from=wolfi-inputs,target=/wolfi-inputs python3 wolfi_build.py fetch
# apko command, input directory and tag are all fixed; no registry publishing, network, shared daemon or host paths.
RUN --network=none apko=/work/apko; python3 wolfi_build.py verify-apko && test -x "$apko" \
 && mkdir /work/oci /work/sbom \
 && "$apko" lock /work/wolfi.apko.yaml --arch amd64 --output /work/resolved.lock.json \
 && "$apko" build /work/wolfi.apko.yaml deepresearch-web-base:locked /work/oci/ \
      --arch amd64 --lockfile /work/resolved.lock.json --sbom-path /work/sbom --vcs=false --offline \
 && python3 wolfi_build.py materialize

# Project-owned fixed loopback health probe. Same official fixed Go builder as existing components.
FROM golang:1.27.5-alpine3.24@sha256:b06f2e2c1335c73a9a528db388690cf5190e2d93d1352bfe962ddd2cfc21b968 AS web-health-probe
RUN apk add --no-cache --upgrade 'busybox>=1.37.0-r35' 'busybox-binsh>=1.37.0-r35' 'ssl_client>=1.37.0-r35' \
    'libcrypto3>=3.5.10-r0' 'libssl3>=3.5.10-r0' 'zlib>=1.4-r0'
WORKDIR /probe
ENV CGO_ENABLED=0 GO111MODULE=off GOOS=linux GOARCH=amd64 GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off GOENV=off
COPY docker/web_health_probe.go docker/web_health_probe_test.go docker/web_health_probe_go_licenses.sha256 ./
RUN --network=none test "$(go env GOVERSION)" = go1.27.5 \
 && go test -timeout=30s web_health_probe.go web_health_probe_test.go \
 && mkdir -p /out/go-notices \
 && go build -buildmode=exe -trimpath -buildvcs=false -ldflags=-buildid= -o /out/deepresearch-web-health-probe web_health_probe.go \
 && go version -m /out/deepresearch-web-health-probe > /out/web-health-probe-buildinfo.txt \
 && go list -deps -f '{{.ImportPath}} {{.Standard}}' web_health_probe.go > /out/web-health-probe-stdlib.unsorted \
 && LC_ALL=C sort /out/web-health-probe-stdlib.unsorted > /out/web-health-probe-stdlib.txt \
 && awk '$2 != "true" && $1 != "command-line-arguments" {exit 1}' /out/web-health-probe-stdlib.txt \
 && (cd "$(go env GOROOT)" && sha256sum -c /probe/web_health_probe_go_licenses.sha256 \
     && while read -r checksum path; do mkdir -p "/out/go-notices/$(dirname "$path")" \
       && cp "$path" "/out/go-notices/$path" || exit 1; done < /probe/web_health_probe_go_licenses.sha256) \
 && (sha256sum web_health_probe.go web_health_probe_test.go web_health_probe_go_licenses.sha256 \
     && sha256sum /out/deepresearch-web-health-probe /out/web-health-probe-buildinfo.txt /out/web-health-probe-stdlib.txt) \
 > /out/web-health-probe-identity.txt

FROM scratch
COPY --from=wolfi-runtime-builder /out/rootfs/ /
COPY --from=web-health-probe /out/deepresearch-web-health-probe /usr/local/bin/deepresearch-web-health-probe
COPY --from=web-health-probe /out/web-health-probe-identity.txt /out/web-health-probe-buildinfo.txt /out/web-health-probe-stdlib.txt /etc/deepresearch/
COPY --from=web-health-probe /out/go-notices/ /usr/share/licenses/deepresearch-web-health-probe/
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
