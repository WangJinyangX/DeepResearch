# DeepResearch OTLP collector

The distribution retains the OTLP receiver, batch processor, OTLP and
OTLP/HTTP exporters, and the env, file, HTTP, HTTPS and YAML configuration
providers. The checked-in configuration uses traces and logs. Adding a
component requires a new review of the selection in `manifest.yaml`.

The official Collector Builder generated the Go sources. The manifest and
generated CLI retain `0.163.2-security-20261028`. The pinned runtime base
is the 0.163.2 contrib image. Its replacement executable uses the main
module `deepresearch/otelcol`. The image recipe labels that build
`0.163.2-security-20261210`. Use the image digest and dependency locks
to distinguish builds with the same version strings.

The maintained `source/go.mod` and `source/go.sum` pin x/net v0.64.0,
x/crypto v0.60.0, the trace and metric exporters v1.48.0 and the log
exporters v0.24.0. After regenerating sources, reapply and verify the
reviewed module selection before updating `source.lock.json`.

`deployment/docker/Dockerfile.otel-collector` uses Go 1.27.5 for Linux
amd64 with CGO disabled, the `grpcnotrace` tag and read-only locks.
Verify the complete package graph and the actual `/otelcol-contrib`
build information, including the absence of go-jose. Scan the candidate
image and run `validate` with the complete deployment configuration.
