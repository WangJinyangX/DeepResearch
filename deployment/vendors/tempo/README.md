# Tempo dependency rebuild

`deployment/docker/Dockerfile.tempo` keeps the Tempo 2.10.10 source tag,
user and entrypoint. The runtime uses the pinned static Debian base and
copies the rebuilt executable and its runtime files into separate layers.
Check the annotated tag and commit before applying `otlp-http-metadata.patch`. The recipe builds `/tempo`
with Go 1.27.5 and read-only Go module locks.

The default build fetches the annotated tag from GitHub. For a repeat
build with a retained upstream Git pack, check its SHA-256 against
`git_pack_sha256` in `source.lock.json`. Place only that file, named
`tempo.pack`, in a separate directory outside the build context. Add
`--build-arg TEMPO_GIT_TRANSPORT=pack --build-context tempo-git-input=<directory>`
to the Docker Buildx command. This option only replaces the Git transfer.
Git checks the object graph, annotated tag, commit and source tree before
checkout. A missing or different pack fails the build. Record the chosen
transport and the actual build materials with each candidate.

The locks select go-jose v4.1.6, x/net v0.64.0, x/crypto v0.60.0 and
exporterhelper v0.164.0. The OTLP trace and metric exporters use v1.48.0
and the log exporters use v0.24.0. The Compose storage and OTLP
interfaces remain on Tempo 2.10.10.

For each candidate, check the full package graph and the compiled
module versions, then verify the ELF digest, image scan and storage
and OTLP compatibility. The exact Tempo applicability review and the
all-severity review must cover the candidate binary and its build inputs.

The CI job extracts the executable from the built image and reads its
Go build information before applying both gates. Its artifact includes
the image inspection, digest receipt, Go build information and version
output. Keep the executable with the local review materials and verify
its digest against the receipt before comparing candidates.
