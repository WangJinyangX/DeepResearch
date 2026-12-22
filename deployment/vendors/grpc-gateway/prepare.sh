#!/bin/sh
# Apply the disabled mode from upstream 72123cd4f32545f6e1376873f412dcdcbcf29acc
# to v1 without adding a new public option. Keep the standard path fallback.
set -eu
test "$GOMODCACHE" = /tmp/build-modules
module=github.com/grpc-ecosystem/grpc-gateway
grep -Fx "$module v1.16.0 h1:gmcG1KaJ57LophUzW0Hy8NmPhnMZb4M0+kPpLofRdBo=" go.sum
go mod download "$module"
src="$GOMODCACHE/$module@v1.16.0/runtime"
test "$(go list -mod=readonly -f '{{.Dir}}' "$module/runtime")" = "$src"
cd "$src/.."
printf '%s  %s\n' \
    'd21b6ed39d5267dbf51c60bb2e97a092f4c641abf980985cc14de073867a6d10' runtime/mux.go \
    '6b9310dc67795df24602093df87f95165631029ae31b4fb034c92a9ff12bfad0' /gateway/disable-method-override.patch | sha256sum -c -
chmod u+w runtime
patch -p1 < /gateway/disable-method-override.patch
echo '8c905184cd2f07bdb9ede57a9c855f65abd5ee3f979577340ca71ff577610c0d  runtime/mux.go' | sha256sum -c -
digest=$(sha256sum runtime/mux.go)
printf '%s  go-context/mux.go\n' "${digest%% *}" > /tmp/gateway.sha256
