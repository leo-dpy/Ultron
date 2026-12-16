#!/usr/bin/env bash
# Usage: excel_maj.sh <fichier.xlsx téléchargé> <numero>
# Applique les modifications validées par Léo (travail/<numero>.json) sur une copie locale.
set -euo pipefail
ici="$(cd "$(dirname "$0")/../../.." && pwd)"
py="$ici/.venv/bin/python"; [ -x "$py" ] || py=python3
cd "$ici/backend" && exec "$py" -m ultron.excel_maj "$@"
