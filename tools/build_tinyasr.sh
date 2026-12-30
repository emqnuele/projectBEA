#!/usr/bin/env bash
#
# Builds the TinyASR library she ships with, for every machine she runs on.
#
#   tools/build_tinyasr.sh
#
# There is no package to install it from that covers Windows, both Macs and
# Python 3.11, so the builds live in src/modules/STT/tinyasr_lib. One machine
# makes all five: zig is the linker. Needs rustup and uv, nothing else.

set -euo pipefail

# the engine, pinned: the C API changes between commits, and tinyasr.py checks its version
COMMIT=c2e03f26442ab2e4b9e14c3919a85eede2f86d84
REPO=https://github.com/dkaraush/tinyasr

OUT="$(cd "$(dirname "$0")/.." && pwd)/src/modules/STT/tinyasr_lib"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

git init -q "$WORK/tinyasr"
cd "$WORK/tinyasr"
git remote add origin "$REPO"
# its models are in the same repository, a gigabyte of them: only the source is fetched
git config remote.origin.promisor true
git config remote.origin.partialclonefilter blob:none
git sparse-checkout set src include
git fetch -q --depth 1 --filter=blob:none origin "$COMMIT"
git checkout -q FETCH_HEAD

export CARGO_TARGET_DIR="$WORK/target" MACOSX_DEPLOYMENT_TARGET=11.0

build() {  # target, what cargo calls the file, what she calls it, extra linker flags
  rustup target add "${1%.2.17}" >/dev/null 2>&1
  RUSTFLAGS="--remap-path-prefix=$WORK=/build --remap-path-prefix=$HOME=/home ${4:-}" \
    uv tool run --from cargo-zigbuild==0.25.1 --with ziglang==0.17.1 \
    cargo-zigbuild rustc --quiet --release --lib --features c-api --crate-type cdylib \
    --config 'profile.release.strip="symbols"' --target "$1"
  cp "$CARGO_TARGET_DIR/${1%.2.17}/release/$2" "$OUT/$3"
  echo "$3"
}

NAME="-C link-arg=-Wl,-install_name,@rpath/libtinyasr.dylib"
mkdir -p "$OUT"
build x86_64-unknown-linux-gnu.2.17  libtinyasr.so    linux-x86_64.so
build aarch64-unknown-linux-gnu.2.17 libtinyasr.so    linux-arm64.so
build aarch64-apple-darwin           libtinyasr.dylib macos-arm64.dylib "$NAME"
build x86_64-apple-darwin            libtinyasr.dylib macos-x86_64.dylib "$NAME"
build x86_64-pc-windows-gnu          tinyasr.dll      windows-x86_64.dll
cp LICENSE "$OUT/LICENSE" 2>/dev/null || git show FETCH_HEAD:LICENSE > "$OUT/LICENSE"
