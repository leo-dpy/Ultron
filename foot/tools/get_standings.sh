#!/usr/bin/env bash
# Usage: get_standings.sh <fra.1|eng.1|esp.1|ger.1>
# Classement d'une ligue. Source: ESPN.
set -euo pipefail
case "${1:-}" in fra.1|eng.1|esp.1|ger.1) ;; *) echo "Usage: $0 <fra.1|eng.1|esp.1|ger.1>" >&2; exit 2;; esac
url="https://site.api.espn.com/apis/v2/sports/soccer/$1/standings"
curl -sf -m 20 "$url" | python3 -I -c '
import sys, json, datetime
d = json.load(sys.stdin)
c = d["children"][0]
print("Source: ESPN (%s)" % sys.argv[1])
print("Ligue: %s - saison %s" % (d.get("name", c.get("name")), c.get("name")))
print("Récupéré le: %s" % datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
print("Rang | Équipe | Pts | J | V-N-D | Diff")
for e in c["standings"]["entries"]:
    s = {x["name"]: x["displayValue"] for x in e["stats"]}
    print("%s | %s | %s | %s | %s-%s-%s | %s" % (s.get("rank"), e["team"]["displayName"], s.get("points"), s.get("gamesPlayed"), s.get("wins"), s.get("ties"), s.get("losses"), s.get("pointDifferential")))
' "$url"
