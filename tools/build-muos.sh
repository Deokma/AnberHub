#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
sdk="${ANBERHUB_MUOS_SDK:-$HOME/.cache/sonic-muos-sdk}"
gfx="${ANBERHUB_GRAPHICS_ROOT:-$HOME/.cache/sonic-arm64-jammy/sysroot}"
lib="$gfx/usr/lib/aarch64-linux-gnu"
export LD_LIBRARY_PATH="$sdk/hostlib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
mkdir -p "$root/build/arm64"
"$sdk/root/usr/bin/aarch64-linux-gnu-g++-11" --sysroot="$sdk/root" -std=c++17 -O2 -mcpu=cortex-a53 \
  -I"$gfx/usr/include/SDL2" -I"$gfx/usr/include/aarch64-linux-gnu" \
  "$root/src/main.cpp" -L"$lib" -lSDL2 -static-libstdc++ -static-libgcc \
  -Wl,-rpath-link,"$lib" -Wl,-rpath-link,"$lib/pulseaudio" -Wl,-rpath-link,"$gfx/lib/aarch64-linux-gnu" \
  -o "$root/build/arm64/anberhub"
file "$root/build/arm64/anberhub"
aarch64-linux-gnu-readelf -d "$root/build/arm64/anberhub" | grep NEEDED
aarch64-linux-gnu-readelf -V "$root/build/arm64/anberhub" | grep -o 'GLIBC_[0-9.]*' | sort -Vu | tail -1
