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

# Official, immutable Debian13/Temurin21.0.13.1+2 linux/amd64 child (not a floating runtime base).
FROM gcr.io/distroless/java21-debian13:nonroot@sha256:6346651abcb5366c643d3fa9cb7cf9b1239df4fa908c0c9244fb6bd7fead96f1
WORKDIR /app
COPY --from=build /workspace/target/business-backend-0.1.0.jar app.jar
COPY --from=build /workspace/source-fingerprint.txt /app/source-fingerprint.txt
COPY --from=build /workspace/runtime-probe/ /app/runtime-probe/
COPY --from=build /workspace/runtime-probe-fingerprint.txt /app/runtime-probe-fingerprint.txt
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/usr/bin/java", "-XX:MaxRAMPercentage=75", "-jar", "/app/app.jar"]
