FROM maven:3.9.11-eclipse-temurin-21@sha256:6fdc855a6ed81d288ca7ca37ac6ff5e9308b612485c0801d70b25a858c83d237 AS build
WORKDIR /workspace
COPY business-backend/pom.xml .
COPY business-backend/src src
COPY business-backend/maven-container-settings.xml /tmp/maven-container-settings.xml
COPY business-backend/Dockerfile /workspace/Dockerfile
COPY business-backend/runtime/HealthProbe.java business-backend/runtime/HealthProbeTest.java runtime/
RUN cp /tmp/maven-container-settings.xml /workspace/maven-container-settings.xml \
    && (sha256sum pom.xml Dockerfile maven-container-settings.xml runtime/HealthProbe.java runtime/HealthProbeTest.java; find src/main -type f -print0 | sort -z | xargs -0 sha256sum) > /workspace/source-fingerprint.txt
RUN --mount=type=cache,target=/root/.m2 \
    for attempt in 1 2 3; do \
      mvn -B -Dmaven.artifact.threads=2 --strict-checksums --settings /tmp/maven-container-settings.xml -DskipTests -Dmaven.wagon.http.retryHandler.count=5 package && exit 0; \
      find /root/.m2 -name '*.lastUpdated' -delete; \
      sleep $((attempt * 3)); \
    done; exit 1

# Compile and verify the standalone shell-free probe in the existing isolated build stage.
# Test-only classes never enter the runtime image.
RUN --network=none mkdir -p /workspace/runtime-probe /workspace/runtime-probe-tests \
    && javac --release 21 -d /workspace/runtime-probe runtime/HealthProbe.java \
    && javac --release 21 -cp /workspace/runtime-probe -d /workspace/runtime-probe-tests runtime/HealthProbeTest.java \
    && java -cp /workspace/runtime-probe:/workspace/runtime-probe-tests HealthProbeTest \
    && (cd /workspace/runtime-probe && sha256sum HealthProbe.class 'HealthProbe$Check.class') > /workspace/runtime-probe-fingerprint.txt

# The original application build is unchanged. Resolve the exact official Wolfi base separately.
# An optional named build context can supply the same signed inputs locally.
FROM scratch AS wolfi-inputs
FROM debian:trixie-slim@sha256:38a76d01668772e381ad2826d876627c89e7133e2f8a0f5d567306798b0f2a16 AS backend-wolfi-runtime-builder
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 openssl ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY business-backend/Dockerfile business-backend/Dockerfile
COPY business-backend/runtime/wolfi-backend-packages.lock.json business-backend/runtime/wolfi-backend.apko.yaml business-backend/runtime/wolfi-backend-jre-manifest.json business-backend/runtime/wolfi_backend_build.py business-backend/runtime/
COPY frontend/docker/wolfi_build.py frontend/docker/apko-source-tool-signature.json frontend/docker/
# Exact same Git receipt, also at the original APKO executable verifier work-root path.
COPY frontend/docker/apko-source-tool-signature.json /work/apko-source-tool-signature.json
RUN --mount=type=bind,from=wolfi-inputs,target=/wolfi-inputs PYTHONPATH=/work python3 business-backend/runtime/wolfi_backend_build.py fetch
RUN --network=none apko=/work/apko; PYTHONPATH=/work python3 business-backend/runtime/wolfi_backend_build.py verify-apko && test -x "$apko" \
 && mkdir /work/oci /work/sbom \
 && "$apko" lock /work/business-backend/runtime/wolfi-backend.apko.yaml --arch amd64 --output /work/resolved.lock.json \
 && "$apko" build /work/business-backend/runtime/wolfi-backend.apko.yaml deepresearch-backend-base:locked /work/oci/ \
      --arch amd64 --lockfile /work/resolved.lock.json --sbom-path /work/sbom --vcs=false --offline \
 && PYTHONPATH=/work python3 business-backend/runtime/wolfi_backend_build.py materialize

FROM scratch
COPY --from=backend-wolfi-runtime-builder /out/rootfs/ /
WORKDIR /app
COPY --from=build /workspace/target/business-backend-0.1.0.jar app.jar
COPY --from=build /workspace/source-fingerprint.txt /app/source-fingerprint.txt
COPY --from=build /workspace/runtime-probe/ /app/runtime-probe/
COPY --from=build /workspace/runtime-probe-fingerprint.txt /app/runtime-probe-fingerprint.txt
COPY --from=backend-wolfi-runtime-builder /work/backend-base-identity.json /app/backend-base-identity.json
COPY --from=backend-wolfi-runtime-builder /work/backend-runtime-source-fingerprint.txt /app/backend-runtime-source-fingerprint.txt
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/usr/bin/java", "-XX:MaxRAMPercentage=75", "-jar", "/app/app.jar"]
