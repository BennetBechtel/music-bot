#!/bin/sh
# Format, lint, types and tests in the Python 3.13 container (the image's version).
# CI (.forgejo/workflows/check.yml) runs the same steps. Dependencies are cached in the
# podman volume musicbot-check-venv; `podman volume rm musicbot-check-venv` resets it.
#
#   scripts/check.sh        check only
#   scripts/check.sh --fix  apply ruff formatting and safe lint fixes first
set -eu
cd "$(dirname "$0")/.."
fix=0
[ "${1:-}" = "--fix" ] && fix=1
exec podman run --rm -e FIX="$fix" -v .:/src:Z -v musicbot-check-venv:/venv -w /src \
  python:3.13-slim sh -c '
  set -e
  [ -x /venv/bin/python ] || python -m venv /venv
  /venv/bin/pip install -q --disable-pip-version-check -r requirements-dev.txt
  . /venv/bin/activate
  if [ "$FIX" = 1 ]; then ruff format -q . && ruff check -q --fix . || true; fi
  ruff format --check .
  ruff check .
  mypy
  pytest -q
'
