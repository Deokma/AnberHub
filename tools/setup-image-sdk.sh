#!/usr/bin/env bash
set -euo pipefail
dir="${ANBERHUB_IMAGE_SDK:-$HOME/.cache/anberhub-image-sdk}"
mkdir -p "$dir"
cd "$dir"
for arch in aarch64 x86-64; do
    f="libwebp-1.6.0-linux-$arch.tar.gz"
    case "$arch" in
      aarch64) hash=69f5eebe203e0f3942fe37986209a1725741be19c152950a4283b376c95ec798;;
      x86-64) hash=1c5ffab71efecefa0e3c23516c3a3a1dccb45cc310ae1095c6f14ae268e38067;;
    esac
    if [ ! -s "$f" ]; then
        curl --fail --location --proto '=https' --proto-redir '=https' --max-time 120 -o "$f" "https://storage.googleapis.com/downloads.webmproject.org/releases/webp/$f"
    fi
    printf '%s  %s\n' "$hash" "$f" | sha256sum -c -
    tar -xzf "$f"
done
