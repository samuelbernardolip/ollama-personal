#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="${SCRIPT_DIR}/continue-mcp-rag-server.py"
TARGET_DIR="${HOME}/.continue/mcp-rag"
TARGET="${TARGET_DIR}/server.py"
PYTHON="${TARGET_DIR}/.venv/bin/python"

if [[ ! -f "${SOURCE}" ]]; then
  printf 'Template not found: %s\n' "${SOURCE}" >&2
  exit 1
fi

mkdir -p "${TARGET_DIR}"
install -m 0644 "${SOURCE}" "${TARGET}"

if [[ -x "${PYTHON}" ]]; then
  "${PYTHON}" -m py_compile "${TARGET}"
  printf 'Updated and compiled %s\n' "${TARGET}"
else
  printf 'Updated %s\n' "${TARGET}"
  printf 'Virtualenv Python not found at %s; skipped compile check.\n' "${PYTHON}"
fi
