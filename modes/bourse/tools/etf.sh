#!/usr/bin/env bash
# Usage : etf.sh [1J|1S|1M|6M|1A]
# Cours de l'ETF PEA Monde (Yahoo Finance) via l'API locale d'Ultron, avec la source et l'heure.
set -euo pipefail
curl -sS -f -m 20 "http://127.0.0.1:${ULTRON_PORT:-8080}/api/bourse/etf?periode=${1:-1J}"
echo
