#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"

chmod +x "${REPO_DIR}/bin/cdocker" "${REPO_DIR}/bin/cdocker-compose"
mkdir -p "${BIN_DIR}"
ln -sf "${REPO_DIR}/bin/cdocker" "${BIN_DIR}/cdocker"
ln -sf "${REPO_DIR}/bin/cdocker-compose" "${BIN_DIR}/cdocker-compose"

echo "[*] Installed cdocker and cdocker-compose to ${BIN_DIR}"
if [[ ":${PATH}:" != *":${BIN_DIR}:"* ]]; then
  echo "[!] Add ${BIN_DIR} to your PATH: export PATH=\"\${HOME}/.local/bin:\${PATH}\""
fi

if [[ "${1:-}" == "--with-skill" ]]; then
  SKILL_DIR="${HOME}/.gemini/config/skills/cdocker"
  mkdir -p "${SKILL_DIR}"
  cp -r "${REPO_DIR}/skills/cdocker/." "${SKILL_DIR}/"
  echo "[*] Installed agent skill to ${SKILL_DIR}"
fi

"${BIN_DIR}/cdocker" --version
