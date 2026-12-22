#!/bin/sh
# uv extracts sdists into random directories. Normalize the source path embedded by rustc.
case "$CARGO_MANIFEST_DIR" in
    /root/.cache/uv/sdists-*/src*) exec "$@" --remap-path-prefix="${CARGO_MANIFEST_DIR%%/include/cargo/*}=/source" ;;
    *) exec "$@" ;;
esac
