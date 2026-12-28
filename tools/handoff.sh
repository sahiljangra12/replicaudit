#!/usr/bin/env bash
# Encrypted hand-off of the downloaded materials between two jobs of a public repository.
# Workflow artifacts of public repositories can be downloaded by anyone who is signed in to GitHub, so the materials
# are encrypted for a key pair that exists only in the memory of the receiving runner. No stored secret is needed.
#   handoff.sh keygen DIR                 DIR/key.pem (stays here) and DIR/pub.pem (published)
#   handoff.sh seal   PUB.pem IN OUT      hybrid: AES-256 + HMAC for the file, RSA-OAEP for the random key
#   handoff.sh open   KEY.pem IN OUT
set -euo pipefail
umask 077
case "$1" in
  keygen) mkdir -p "$2"; openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$2/key.pem" 2>/dev/null; openssl pkey -in "$2/key.pem" -pubout -out "$2/pub.pem" ;;
  seal)
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    openssl rand -hex 32 > "$t/k"; openssl rand -hex 32 > "$t/m"; cat "$t/k" "$t/m" > "$t/km"
    openssl pkeyutl -encrypt -pubin -inkey "$2" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 -in "$t/km" -out "$t/key.enc"
    openssl enc -aes-256-ctr -pbkdf2 -pass "file:$t/k" -in "$3" -out "$t/data.enc"
    openssl dgst -sha256 -mac HMAC -macopt "hexkey:$(cat "$t/m")" -binary "$t/data.enc" > "$t/mac"
    tar -cf "$4" -C "$t" key.enc mac data.enc ;;
  open)
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    tar -xf "$3" -C "$t" key.enc mac data.enc
    openssl pkeyutl -decrypt -inkey "$2" -pkeyopt rsa_padding_mode:oaep -pkeyopt rsa_oaep_md:sha256 -in "$t/key.enc" -out "$t/km"
    sed -n 1p "$t/km" > "$t/k"; sed -n 2p "$t/km" > "$t/m"
    openssl dgst -sha256 -mac HMAC -macopt "hexkey:$(cat "$t/m")" -binary "$t/data.enc" | cmp -s - "$t/mac" || { echo "the materials were changed on the way" >&2; exit 1; }
    openssl enc -d -aes-256-ctr -pbkdf2 -pass "file:$t/k" -in "$t/data.enc" -out "$4" ;;
  *) echo "usage: handoff.sh keygen|seal|open" >&2; exit 2 ;;
esac
