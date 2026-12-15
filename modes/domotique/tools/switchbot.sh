#!/usr/bin/env bash
# Usage : switchbot.sh etat
#         switchbot.sh <led|ampoule|clim|chauffage|tv> <on|off>
#         switchbot.sh <led|ampoule> couleur <blanc|rouge|vert|bleu|jaune|violet>
# Passe par l'API locale d'Ultron (les secrets SwitchBot restent dans le .env du serveur).
set -euo pipefail
API="http://127.0.0.1:${ULTRON_PORT:-8080}/api/domotique"
case "${1:-}" in
  etat) curl -sS -f -m 15 "$API" ;;
  led|ampoule|clim|chauffage|tv)
    case "${2:-}" in
      on|off) curl -sS -m 15 -X POST "$API/$1/$2" ;;
      couleur) [ -n "${3:-}" ] || { echo "couleur manquante" >&2; exit 2; }; curl -sS -m 15 -X POST "$API/$1/couleur?couleur=$3" ;;
      *) echo "action inconnue : on, off ou couleur" >&2; exit 2 ;;
    esac ;;
  *) sed -n '2,4p' "$0" >&2; exit 2 ;;
esac
echo
