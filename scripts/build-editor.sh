#!/bin/sh
# Rebuild the vendored front-end files of the web-shell from tools/editor/package-lock.json.
# Needs Node/npm only here; the outputs are committed, so running aise never needs Node.
set -eu
cd "$(dirname "$0")/../tools/editor"
VENDOR=../../src/aise/web/static/vendor
mkdir -p "$VENDOR"

if [ -f package-lock.json ]; then npm ci --ignore-scripts --no-audit --no-fund; else npm install --ignore-scripts --no-audit --no-fund; fi

cp node_modules/htmx.org/dist/htmx.min.js "$VENDOR/htmx.min.js"
cp node_modules/htmx-ext-sse/dist/sse.min.js "$VENDOR/htmx-sse.min.js"
cp node_modules/mermaid/dist/mermaid.min.js "$VENDOR/mermaid.min.js"
node_modules/.bin/esbuild editor.js --bundle --minify --format=iife --legal-comments=none \
  --outfile="$VENDOR/codemirror.bundle.js"

ls -l "$VENDOR"
