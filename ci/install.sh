#!/usr/bin/env bash
# Install pinned tools from ci/tools.txt: ci/install.sh NAME... A wrong checksum stops the job.
set -euo pipefail

list="$(dirname "$0")/tools.txt"
bin="$RUNNER_TEMP/tools"
mkdir -p "$bin"

for name in "$@"; do
  read -r _ sha256 url < <(grep "^$name " "$list")
  file="$RUNNER_TEMP/$(basename "$url")"
  curl --fail --silent --show-error --location --retry 3 --output "$file" "$url"
  echo "$sha256  $file" | sha256sum --check --quiet
  case "$file" in
    *.tar.gz) tar --extract --gzip --file "$file" --directory "$bin" "$name" ;;
    *.zip) unzip -q -o "$file" "$name" -d "$bin" ;;
    *) mv "$file" "$bin/$name" ;;
  esac
  chmod +x "$bin/$name"
  echo "installed $(basename "$url")"
done

echo "$bin" >> "$GITHUB_PATH"
