#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
command -v mkcert >/dev/null || { echo 'Install mkcert first: brew install mkcert'; exit 1; }
if [[ -f .venv/bin/activate ]]; then source .venv/bin/activate; fi
umask 077
mkdir -p .certs
if [[ ! -s .certs/localhost.pem || ! -s .certs/localhost-key.pem ]]; then
  mkcert -install
  mkcert -cert-file .certs/localhost.pem -key-file .certs/localhost-key.pem localhost 127.0.0.1 ::1
fi
export PORT="${PORT:-8001}" COOKIE_SECURE=1 HOST=127.0.0.1 TLS_CERT=.certs/localhost.pem TLS_KEY=.certs/localhost-key.pem
unset PUBLIC_ORIGIN
printf 'Open https://localhost:%s (not http://)\n' "${PORT:-8001}"
exec python app.py
